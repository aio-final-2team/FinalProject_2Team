"""[TEST] 투약·귀가가 '할 날'(care_date)에 맞는 아이 칸에 뜨는지, 섞인 글·두 아이·완료 되돌리기를 임시 DB에서 봐요."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem
from app.modules.requests import care_read, commands, ports
from tests.integration.db.test_a_dispatch_store import assign, deadline
from tests.integration.db.test_care_read import BASE, Reader, agent as agent, listed, login
from tests.integration.db.test_fx_note_claim_guard import claimed_care, review

TODAY = lambda: datetime.now(KST).date()  # noqa: E731


def submit(client, req_type, body, who="parent01", child=seed.CHILD, **fields):
    result = client.post(BASE + "/requests", headers=login(client, who), json={
        "client_request_id": str(uuid4()), "child_id": str(child), "type": req_type, "body": body, **fields})
    return result


def row(rid):
    with transaction() as connection:
        return dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": rid}).mappings().one())


def test_screen_date_is_kept_and_listed_everywhere(db_client, seeded_db):
    tomorrow = TODAY() + timedelta(days=1)
    result = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요", care_date=str(tomorrow))
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    assert row(rid)["care_date"] == tomorrow and row(rid)["care_detail"]["care_date_source"] == "screen"
    assert listed(db_client, rid)["care_date"] == str(tomorrow)
    mine = db_client.get(BASE + "/requests", headers=login(db_client, "parent01")).json()["items"]
    assert next(i for i in mine if i["id"] == rid)["care_date"] == str(tomorrow)
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent01")).json()
    assert detail["care"]["care_date"] == str(tomorrow)


@pytest.mark.parametrize("kind,offset", [("medication", -1), ("pickup", 32), ("inquiry", 1)])
def test_date_outside_range_or_on_other_types_is_refused(db_client, seeded_db, kind, offset):
    result = submit(db_client, kind, "[TEST] 날짜 시험", care_date=str(TODAY() + timedelta(days=offset)))
    assert result.status_code == 422, result.text


def test_no_date_means_the_sent_day(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 시럽 2.5ml").json()["request"]["id"]
    assert row(rid)["care_date"] == TODAY() and row(rid)["care_detail"]["care_date_source"] is None
    assert listed(db_client, rid)["care_checks"] == []


@pytest.mark.parametrize("answer,expected,checks", [
    (1, 1, []), ("none", 0, []), ("unclear", 0, ["date"]), ("2001-01-01", 0, ["date"]), ("내일", 0, ["date"]),
])
def test_ai_read_date_moves_the_request_or_asks_to_check(db_client, seeded_db, answer, expected, checks):
    rid = submit(db_client, "pickup", "[TEST] 내일 할머니가 데리러 가요").json()["request"]["id"]
    value = str(TODAY() + timedelta(days=answer)) if isinstance(answer, int) else answer
    care_read.read_care(rid, Reader({"pickup_name": None, "pickup_relation": "할머니", "care_date": value}))
    item = listed(db_client, rid)
    assert item["care_date"] == str(TODAY() + timedelta(days=expected)) and item["care_checks"] == checks
    assert item["date_unclear"] == bool(checks)
    assert row(rid)["care_date"] == (None if checks else TODAY() + timedelta(days=expected))
    assert item["pickup_relation"] == "할머니"


def test_today_lists_for_notes_and_answers_follow_care_date(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 내일 점심 시럽 2.5ml 먹여 주세요").json()["request"]["id"]
    care_read.read_care(rid, Reader({"care_date": str(TODAY() + timedelta(days=1))}))
    with transaction() as connection:
        room = row(rid)["classroom_id"]
        scope = Scope(org_id=row(rid)["org_id"], classroom_id=room, actor_id=seed.TEACHER, child_id=seed.CHILD, today=TODAY())
        ids = lambda day: [str(r["id"]) for r in ports.care_requests(connection, scope.org_id, scope, day)]  # noqa: E731
        assert rid not in ids(TODAY()) and rid in ids(TODAY() + timedelta(days=1))


def test_sibling_named_in_the_same_request_gets_a_check_on_their_own_child(db_client, seeded_db):
    noeul, bada = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER
    rid = submit(db_client, "pickup", "[TEST] 노을이랑 바다 둘 다 제가 데리러 갈게요", who="parent02", child=noeul).json()["request"]["id"]
    reader = Reader({"pickup_relation": None, "care_date": "none", "for_children": ["노을", "바다"], "other_child": False})
    care_read.read_care(rid, reader)
    with transaction() as connection:
        copies = connection.execute(text("SELECT * FROM requests WHERE child_id=:c AND type='pickup'"),
                                    {"c": bada}).mappings().all()
    assert len(copies) == 1 and copies[0]["care_detail"]["care_checks"] == ["sibling"]
    assert copies[0]["care_detail"]["copied_from"] == rid and copies[0]["status"] == "received"
    care_read.read_care(rid, reader)  # 다시 읽어도 하나뿐이에요(이미 읽음)
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM requests WHERE child_id=:c"), {"c": bada}) == 1


def test_sibling_copy_keeps_the_original_day_after_midnight(db_client, seeded_db):
    noeul, bada, yesterday = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER, TODAY() - timedelta(days=1)
    rid = submit(db_client, "pickup", "[TEST] 오늘 노을이랑 바다 둘 다 제가 데리러 갈게요", who="parent02", child=noeul).json()["request"]["id"]
    with transaction() as connection:  # 어제 밤에 보냈고 자정이 지나서야 읽어요
        connection.execute(text("UPDATE requests SET created_at=created_at-interval '1 day',care_date=:day WHERE id=:id"),
                           {"id": rid, "day": yesterday})
    care_read.read_care(rid, Reader({"care_date": str(yesterday), "for_children": ["노을", "바다"], "other_child": False}))
    with transaction() as connection:
        assert connection.scalar(text("SELECT care_date FROM requests WHERE child_id=:c AND type='pickup'"), {"c": bada}) == yesterday


@pytest.mark.parametrize("picked,copies", [(["노을", "바다"], 1), (["노을"], 0)])
def test_sibling_is_read_even_when_the_registered_guardian_left_no_empty_field(db_client, seeded_db, agent, picked, copies):
    """등록된 보호자와 날짜를 눌러 보내면 빈 칸이 없어요. 그래도 같이 부탁한 형제 칸은 생겨야 해요."""
    noeul, bada, body = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER, "[TEST] 노을이랑 바다 둘 다 제가 데리러 갈게요"
    sent = submit(db_client, "pickup", body, who="parent02", child=noeul, care_date=str(TODAY()),
                  pickup_guardian_id=str(seed.PARENT_OTHER), pickup_time="16:00")
    assert sent.status_code == 202, sent.text
    saved = row(sent.json()["request"]["id"])
    assert care_read.empty_fields("pickup", saved["care_detail"]) == []
    target = Scope(seed.ORG, saved["classroom_id"], seed.PARENT_OTHER, TODAY(), seed.TEACHER, noeul, seed.PARENT_OTHER)
    with seeded_db.begin() as conn:
        version = conn.scalar(text("SELECT max(id) FROM request_messages WHERE request_id=:id"), {"id": saved["id"]})
        event = Incident(seed.ORG, saved["id"], "request", saved["id"], version, "pickup", target, "[TEST]")
        item = WorkItem(1, "pickup")
        key, = assign(conn, event, item)
        claim = store.claim(conn, seed.ORG, key, deadline(conn))
    agent.answer = {"for_children": picked, "other_child": False}
    review(seeded_db, event, replace(item, claim=claim))
    with seeded_db.connect() as conn:
        made = conn.execute(text("SELECT * FROM requests WHERE child_id=:c AND type='pickup'"), {"c": bada}).mappings().all()
    assert len(made) == copies
    if made:
        assert made[0]["care_detail"]["copied_from"] == str(saved["id"]) and made[0]["care_detail"]["pickup_time"] == "16:00"
        assert made[0]["care_date"] == TODAY() and made[0]["care_detail"]["care_checks"] == ["sibling"]


def test_other_familys_child_is_never_created_only_flagged(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] ○○이랑 하늘이 같이 데리러 갈게요").json()["request"]["id"]
    before = len(db_client.get(BASE + "/care-requests?size=100", headers=login(db_client, "teacher01")).json()["items"])
    care_read.read_care(rid, Reader({"care_date": "none", "for_children": ["바다"], "other_child": True}))
    items = db_client.get(BASE + "/care-requests?size=100", headers=login(db_client, "teacher01")).json()["items"]
    assert len(items) == before and next(i for i in items if i["id"] == rid)["care_checks"] == ["other_child"]
    parent_view = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent01")).json()
    assert "other_child" not in str(parent_view.get("request"))


def test_care_mixed_into_an_inquiry_becomes_its_own_care_request(db_client, seeded_db):
    body = "[TEST] 점심 먹고 기침약 4ml 먹여 주세요. 그리고 1월 행사도 알려 주세요"
    rid = submit(db_client, "inquiry", body).json()["request"]["id"]
    with transaction() as connection:
        req = commands.get_request(connection, row(rid)["org_id"], UUID(rid))
        message = commands.messages(connection, req["org_id"], req["id"])[-1]
        item = {"id": uuid4(), "source_kind": "request", "source_id": rid, "seq": 1, "work_type": "medication",
                "child_id": req["child_id"], "classroom_id": req["classroom_id"], "input_version": message["id"],
                "evidence_start": 7, "evidence_end": body.index(".") + 1, "trace_id": None}
        made = commands.create_care_split(connection, req["org_id"], item)
        again = commands.create_care_split(connection, req["org_id"], item)
        stale = commands.create_care_split(connection, req["org_id"], {**item, "input_version": message["id"] + 99})
        inquiry_item = commands.create_care_split(connection, req["org_id"], {**item, "work_type": "inquiry"})
    assert made and made == again and stale is None and inquiry_item is None
    split = listed(db_client, str(made))
    assert split["type"] == "medication" and split["status"] == "received" and split["date_unclear"]
    assert row(made)["care_date"] is None  # 아직 글을 읽지 않았어요
    assert "기침약 4ml" in row(made)["body"] and "행사" not in row(made)["body"]
    assert split["missing_fields"]  # 빈 칸은 그대로 두고 확인 필요


def test_care_split_reads_the_day_from_when_the_parent_sent_it(db_client, seeded_db):
    """밤에 보낸 글을 자정이 지나 나눠도 '내일'은 보낸 날의 다음 날이에요."""
    body, sent_day = "[TEST] 내일 기침약 4ml 먹여 주세요. 행사도 알려 주세요", TODAY() - timedelta(days=1)
    rid = submit(db_client, "inquiry", body).json()["request"]["id"]
    with transaction() as connection:
        for table, key in (("requests", "id"), ("request_messages", "request_id")):
            connection.execute(text(f"UPDATE {table} SET created_at=created_at-interval '1 day' WHERE {key}=:id"), {"id": rid})
        req = commands.get_request(connection, row(rid)["org_id"], UUID(rid))
        message = commands.messages(connection, req["org_id"], req["id"])[-1]
        made = commands.create_care_split(connection, req["org_id"], {
            "id": uuid4(), "source_kind": "request", "source_id": rid, "seq": 1, "work_type": "medication",
            "child_id": req["child_id"], "classroom_id": req["classroom_id"], "input_version": message["id"],
            "evidence_start": 7, "evidence_end": body.index(".") + 1, "trace_id": None})
        split = commands.messages(connection, req["org_id"], made)[-1]
    assert row(made)["care_date"] is None  # 날짜를 읽기 전에는 모름이에요
    assert row(made)["created_at"] == split["created_at"] == message["created_at"]  # AI가 '내일'을 셀 기준


def decide(client, rid, decision, **extra):
    teacher = login(client, "teacher01")
    version = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]["version"]
    return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                       json={"decision": decision, "version": version, **extra})


def test_wrong_completion_can_be_undone_with_a_reason_and_parent_sees_it(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 시럽 2.5ml", medication_name="[TEST] 시럽",
                 medication_dose="2.5ml", medication_time="12:30").json()["request"]["id"]
    assert decide(db_client, rid, "undo", reason_text="[TEST] 잘못 누름").status_code == 409  # 완료 전
    assert decide(db_client, rid, "confirm").status_code == 200
    assert decide(db_client, rid, "complete").status_code == 200
    assert decide(db_client, rid, "undo").status_code == 422  # 이유 없이 못 되돌려요
    undone = decide(db_client, rid, "undo", reason_text="[TEST] 다른 아이 것을 눌렀어요")
    assert undone.status_code == 200, undone.text
    assert undone.json()["request"]["status"] == "assigned"
    care = undone.json()["care"]
    assert care["completed_at"] is None and care["undone"]["reason_text"] == "[TEST] 다른 아이 것을 눌렀어요"
    parent = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent01")).json()
    assert parent["request"]["status"] == "assigned" and parent["care"]["undone"]
    assert row(rid)["closed_at"] is None
    # 완료 알림을 받은 보호자가 약을 먹은 줄 알지 않게, 요청한 보호자에게만 이유와 함께 알림이 가요.
    with transaction() as conn:
        notices = conn.execute(text("SELECT recipient_id,title,body FROM notifications WHERE request_id=:id AND kind='care_undone'"),
                               {"id": rid}).mappings().all()
    assert [(n["recipient_id"], n["title"], n["body"]) for n in notices] == [
        (seed.PARENT, "선생님이 완료를 되돌렸어요", "선생님이 투약 완료를 되돌렸어요. 아직 투약 전이에요. 이유: [TEST] 다른 아이 것을 눌렀어요")]
    assert decide(db_client, rid, "complete").status_code == 200  # 다시 완료할 수 있어요
    assert decide(db_client, rid, "complete").json()["care"]["undone"] is None


def test_care_list_carries_names_doses_and_changed_fields(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 시럽", medication_name="[TEST] 시럽", medication_dose="5ml",
                 medication_time="12:30").json()["request"]["id"]
    parent = login(db_client, "parent01")
    version = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]["version"]
    assert db_client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                           json={"version": version, "medication_dose": "3ml"}).status_code == 200
    item = listed(db_client, rid)
    assert item["medication_name"] == "[TEST] 시럽" and item["medication_dose"] == "3ml"
    assert item["changed_fields"] == ["medication_dose"]


@pytest.mark.parametrize("first,second,expected,checks", [
    (1, "none", 1, []),            # "내일" → "시럽 2.5ml이에요": 할 날은 내일 그대로예요
    (1, 2, 2, []),                 # "내일" → "모레로 바꿔 주세요"
    ("unclear", 1, 1, []),         # 날을 못 정함 → "내일이요": 날짜 확인 표시도 빠져요
    ("unclear", "none", 0, ["date"]),
])
def test_added_message_keeps_the_day_unless_it_names_one(db_client, seeded_db, agent, first, second, expected, checks):
    day = lambda v: str(TODAY() + timedelta(days=v)) if isinstance(v, int) else v  # noqa: E731
    event, item, claim = claimed_care(db_client, seeded_db, "medication")
    agent.answer = {"care_date": day(first)}
    review(seeded_db, event, replace(item, claim=claim))
    rid = str(event.source_id)
    sent = db_client.post(f"{BASE}/requests/{rid}/messages", headers=login(db_client, "parent01"),
                          json={"client_message_id": str(uuid4()), "body": "[TEST] 덧붙인 글"})
    assert sent.status_code < 300, sent.text
    with seeded_db.begin() as conn:
        version = conn.scalar(text("SELECT max(id) FROM request_messages WHERE request_id=:id"), {"id": rid})
        event = replace(event, input_version=version)
        key, = assign(conn, event, item)
        claim = store.claim(conn, seed.ORG, key, deadline(conn))
    agent.answer = {"care_date": day(second)}
    review(seeded_db, event, replace(item, claim=claim))
    saved = listed(db_client, rid)
    assert saved["care_date"] == day(expected) and saved["care_checks"] == checks
    assert row(rid)["care_date"] == (None if checks else TODAY() + timedelta(days=expected))


def test_legacy_note_materials_use_the_care_day_and_supply_a_complete_care_view_row(db_client, seeded_db):
    """[TEST] 다음 날 부탁을 오늘 알림장에 섞지 않고, 상세를 만들 열도 빠뜨리지 않아요."""
    from app.modules.daily_notes.runner import _legacy_materials
    from app.modules.requests.care import view
    from tests.integration.db.test_care_read import submit as send
    from app.core.schedule import KST
    from datetime import datetime, timedelta
    today = datetime.now(KST).date()
    tomorrow = today + timedelta(days=1)
    rid = send(db_client, 'medication', '[TEST] 내일 점심 시럽', care_date=str(tomorrow), medication_name='시럽')
    with seeded_db.connect() as conn:
        args = {'org': seed.ORG, 'class': seed.CLASS_STAR, 'date': today}
        rows = _legacy_materials(conn, {'note_date': today}, args)
        assert rid not in {str(r['id']) for r in rows}
        rows = _legacy_materials(conn, {'note_date': tomorrow}, {**args, 'date': tomorrow})
        request = next(r for r in rows if str(r['id']) == rid)
        assert {'created_at', 'care_date', 'status', 'child_id', 'org_id'} <= set(request)
        assert view(conn, request)['care_date'] == tomorrow
