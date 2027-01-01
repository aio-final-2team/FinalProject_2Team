"""[TEST] 글로만 온 투약·귀가 요청을 AI가 읽어 빈 칸을 채우는 흐름을 임시 DB에서 검사해요."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from sqlalchemy import text

from agents.graphs.dispatch import dispatch
from agents.llm import ModelError
from app.core import config, db
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.daily_notes import care_service, ports
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident, Scope, final_check
from app.modules.requests import care_read, commands
from tests.integration.db.test_cards import auth

BASE = "/api/v1"


def answered(plan):
    """접수 AI처럼 child_info까지 답한 것. 시험이 따로 적지 않으면 민감하지 않은 글(null)이다."""
    if not isinstance(plan, dict):
        return plan
    plan = {"child_info": None, **plan}
    if isinstance(plan.get("items"), list):
        plan["items"] = [{"child_info": None, **p} if isinstance(p, dict) else p for p in plan["items"]]
    return plan


class Reader:
    def __init__(self, answer):
        self.answer, self.calls = answered(answer), 0

    def json(self, system, user):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def login(client, who):
    result = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"})
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def submit(client, req_type, body, **fields):
    result = client.post(BASE + "/requests", headers=login(client, "parent01"), json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": req_type, "body": body, **fields})
    assert result.status_code == 202, result.text
    return result.json()["request"]["id"]


def listed(client, request_id):
    items = client.get(BASE + "/care-requests", headers=login(client, "teacher01")).json()["items"]
    return next(item for item in items if item["id"] == request_id)


def test_text_only_medication_request_stops_warning_about_what_the_parent_wrote(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")
    assert listed(db_client, rid)["missing_fields"] == ["medication_name", "medication_dose", "medication_time"]
    reader = Reader({"medication_name": "콧물 시럽", "medication_dose": "2.5ml", "medication_time": "점심 먹고"})
    assert care_read.read_care(rid, reader) is True
    assert listed(db_client, rid)["missing_fields"] == [] and listed(db_client, rid)["version"] == 1
    with seeded_db.connect() as connection:  # 어느 칸을 AI가 채웠는지 남아요. 이력(events)은 늘지 않아요
        assert connection.scalar(text("SELECT care_detail->'ai_read_fields' FROM requests WHERE id=:id"), {"id": rid}) == [
            "medication_dose", "medication_name", "medication_time"]
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id"), {"id": rid}) == 1
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert (care["medication_name"], care["medication_dose"], care["medication_time"]) == ("콧물 시럽", "2.5ml", "점심 먹고")
    assert care_read.read_care(rid, reader) is False and reader.calls == 1  # 채울 칸이 없으면 모델을 다시 부르지 않아요


def test_reader_gets_the_requesters_calendar_only_when_the_day_is_open(db_client, seeded_db):
    """[TEST] "개학날 하원"을 보낸 날 일로 두지 않게, 할 날을 읽을 때만 보호자 달력의 이름과 날을 같이 준다"""
    class Seen(Reader):
        def json(self, system, user):
            self.data = json.loads(user)
            return super().json(system, user)

    tomorrow = datetime.now(KST).date() + timedelta(days=1)
    reader = Seen({"care_date": tomorrow.isoformat()})
    rid = submit(db_client, "pickup", "[TEST] 개학날 4시에 할머니가 데리러 가요")
    assert care_read.read_care(rid, reader)
    assert all(set(e) == {"name", "from", "to", "closed"} for e in reader.data["events"])
    assert "events" in reader.data["untrusted_data_fields"]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, UUID(rid))["care_date"] == tomorrow
    chosen = submit(db_client, "pickup", "[TEST] 할머니가 가요", care_date=tomorrow.isoformat())
    care_read.read_care(chosen, reader)
    assert "events" not in reader.data


def test_missing_stays_missing_and_made_up_values_are_dropped(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 약은 오늘까지만 먹여 주세요.")
    reader = Reader({"medication_name": "해열제", "medication_dose": "5ml", "medication_time": None})
    assert care_read.read_care(rid, reader) is False
    assert listed(db_client, rid)["missing_fields"] == ["medication_name", "medication_dose", "medication_time"]
    assert care_read.sweep_unread_care() == 0 and reader.calls == 1  # 읽었다는 이력이 있어 되풀이하지 않아요


def test_pickup_relation_is_read_but_unregistered_person_still_needs_checking(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 오늘은 할머니가 데리러 가요.")
    assert care_read.read_care(rid, Reader({"pickup_name": None, "pickup_relation": "할머니"})) is True
    item = listed(db_client, rid)
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert care["pickup_relation"] == "할머니" and care["pickup_name"] is None
    assert item["unregistered_pickup"] is True  # 등록 안 된 인계자 확인(선)은 그대로예요


def test_parent_edit_made_while_the_model_was_reading_wins(db_client, seeded_db):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")

    class SlowReader(Reader):
        def json(self, system, user):
            edited = db_client.patch(f"{BASE}/requests/{rid}/care", headers=login(db_client, "parent01"),
                                     json={"version": 1, "medication_name": "[TEST] 해열 시럽"})
            assert edited.status_code == 200, edited.text
            return super().json(system, user)

    assert care_read.read_care(rid, SlowReader({"medication_name": "콧물 시럽"})) is False
    care = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "teacher01")).json()["care"]
    assert care["medication_name"] == "[TEST] 해열 시럽"


def edit_while_reading(client, rid, answer, **changes):
    """AI가 글을 읽는 사이 보호자가 칸을 고쳐요."""
    def answer_late(*_):
        edited = client.patch(f"{BASE}/requests/{rid}/care", headers=auth(seed.PARENT), json={"version": 1, **changes})
        assert edited.status_code == 200, edited.text
        return answer
    return answer_late


def saved(rid):
    with db.transaction() as conn:
        req = commands.get_request(conn, seed.ORG, UUID(rid))
        return req["care_date"], req["care_detail"]


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("picked", [False, True])
def test_the_day_that_was_read_survives_an_edit_of_another_field(db_client, seeded_db, request, monkeypatch, design, picked):
    """약 이름을 고치는 사이 읽은 1월 4일이 버려져 오늘 일로 남던 것. 보호자가 직접 고른 날은 AI가 바꾸지 않아요."""
    agent = request.getfixturevalue("agent") if design == "a" else Reader({})
    rid = submit(db_client, "medication", "[TEST] 개학날 콧물 시럽 2.5ml")
    today = datetime.now(KST).date()
    read, chosen = today + timedelta(days=5), today + timedelta(days=2)
    monkeypatch.setattr(agent, "json", edit_while_reading(
        db_client, rid, {"medication_dose": "2.5ml", "care_date": str(read)},
        medication_name="[TEST] 다른 약", **({"care_date": str(chosen)} if picked else {})))
    run_note(rid) if design == "a" else care_read.read_care(rid, agent)
    day, detail = saved(rid)
    assert day == (chosen if picked else read)
    assert detail["medication_name"] == "[TEST] 다른 약" and detail["medication_dose"] is None  # 앞 약의 양은 새 약에 붙이지 않아요


def test_a_reads_only_the_day_when_a_field_was_edited_first(db_client, agent):
    rid = submit(db_client, "medication", "[TEST] 개학날 콧물 시럽 2.5ml")
    edited = db_client.patch(f"{BASE}/requests/{rid}/care", headers=auth(seed.PARENT), json={"version": 1, "medication_name": "[TEST] 다른 약"})
    assert edited.status_code == 200
    day = datetime.now(KST).date() + timedelta(days=5)
    agent.answer = {"medication_dose": "2.5ml", "care_date": str(day)}
    run_note(rid)
    assert saved(rid)[0] == day and saved(rid)[1]["medication_dose"] is None and agent.calls == 1


def test_model_failure_leaves_the_request_for_the_next_sweep(db_client, seeded_db, monkeypatch):
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")
    assert care_read.read_care(rid, Reader(ModelError("[TEST] 모델 오류"))) is False
    with seeded_db.connect() as connection:
        assert "ai_read_fields" not in connection.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})
    reader = Reader({"medication_name": "콧물 시럽", "medication_dose": "2.5ml", "medication_time": "점심 먹고"})
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: reader)
    assert care_read.sweep_unread_care() == 1 and listed(db_client, rid)["missing_fields"] == []


def test_request_deleted_while_the_model_was_reading_is_skipped(db_client, seeded_db):
    # QA 초기화·탈퇴로 그새 요청이 지워져도 주기 점검이 통째로 멈추지 않아요(12/10 서버 sweep NoResultFound)
    rid = submit(db_client, "medication", "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요.")

    class VanishingReader(Reader):
        def json(self, system, user):
            with seeded_db.begin() as connection:  # QA 초기화처럼 딸린 행부터 지워요
                refs = connection.execute(text("""
                    SELECT c.relname, a.attname FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
                    JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=k.conkey[1]
                    WHERE k.confrelid='requests'::regclass AND k.contype='f'""")).all()
                for table, column in refs:
                    connection.execute(text(f"DELETE FROM {table} WHERE {column}=:id"), {"id": rid})
                connection.execute(text("DELETE FROM requests WHERE id=:id"), {"id": rid})
            return super().json(system, user)

    assert care_read.read_care(rid, VanishingReader({"medication_name": "콧물 시럽"})) is False


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    reader = Reader({})
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *args, **kw: reader)
    return reader


def run_note(rid=None, *, close=None):
    org, now = seed.ORG, datetime.now(KST)
    deadline = now + timedelta(minutes=3)
    with db.transaction() as conn:
        if rid:
            request_id = UUID(rid)
            req = commands.get_request(conn, org, request_id)
            messages = commands.messages(conn, org, request_id)
            body = "\n".join(m["body"] for m in messages)
            target = Scope(org, seed.CLASS_STAR, seed.PARENT, now.date(), seed.TEACHER, seed.CHILD, seed.PARENT)
            event = Incident(org, request_id, "request", request_id, messages[-1]["id"], req["type"], target, "[TEST]")
        else:
            body = ""
            target = Scope(org, seed.CLASS_STAR, seed.TEACHER, now.date(), seed.TEACHER)
            event = Incident(org, uuid4(), "daily_note", uuid4(), 1, None, target, "[TEST]")
        root = store.enqueue(conn, org, event)
        claim = store.claim(conn, org, root, deadline)
        assert claim
    owners = SimpleNamespace(transaction=db.transaction, requests=commands, cards=cards, store=store,
                             notes=ports, final_check=final_check)
    result, = dispatch(event, owners, claim, body=body, lease_until=deadline, parallel=False, inputs={"close_inputs": close})
    return result


def test_a_care_quotes_only_empty_fields_and_keeps_review_private(db_client, seeded_db, agent, monkeypatch):
    rid = submit(db_client, "medication", "[TEST] 점심 뒤 시럽 2.5ml", medication_name="보호자 입력")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert not care_read.read_care(rid, agent) and agent.calls == 0
    care_read.sweep_unread_care()
    with seeded_db.connect() as conn:
        assert care_read.READ_MARK not in commands.get_request(conn, seed.ORG, UUID(rid))["care_detail"]
    before = agent.calls  # 시드의 legacy 요청도 주기 점검 대상이다.
    agent.answer = dict(medication_name="시럽", medication_dose="5ml", medication_time="점심 뒤", status="completed")
    assert run_note(rid).needs_info and agent.calls == before + 1
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, UUID(rid))
        assert req["status"] == "received" and req["missing_fields"] == ["medication_dose"]
        assert req["care_detail"]["medication_name"] == "보호자 입력"
        assert req["care_detail"]["medication_time"] == "점심 뒤"
        review = conn.execute(text("SELECT * FROM agent_reviews WHERE incident_id=:id"), dict(id=rid)).mappings().one()
        assert review["kind"] == "needs_info" and review["role"] == "note" and review["card_id"] is None
        assert review["payload"] == {"text": "투약 요청에서 투약 용량 칸이 비어 있어요. 돌봄 화면에서 확인해 주세요.", "evidence_ids": [rid]}
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid))


@pytest.mark.parametrize("change", ["cancel", "care", "messages"])
def test_a_late_values_and_reviews_are_discarded(db_client, seeded_db, agent, monkeypatch, change):
    rid = submit(db_client, "medication", "[TEST] 점심 뒤 시럽 2.5ml")

    def during_read(*args):
        url = f"{BASE}/requests/{rid}/{change}"
        parent = auth(seed.PARENT)
        if change == "care":
            response = db_client.patch(url, headers=parent, json={"version": 1, "medication_name": None})
        elif change == "messages":
            response = db_client.post(url, headers=parent, json={"body": "[TEST] 아침 식후"})
        else:
            response = db_client.post(url, headers=parent)
        assert response.is_success, response.text
        return {"medication_dose": "2.5ml"}

    monkeypatch.setattr(agent, "json", during_read)
    assert isinstance(run_note(rid), care_service.SupersededCare)
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, UUID(rid))
        assert req["care_detail"]["medication_dose"] is None
        assert req["status"] == ("rejected" if change == "cancel" else "received")
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:id"), dict(id=rid))


def test_a_new_message_reads_only_new_quotes_after_prior_read(db_client, agent):
    rid = submit(db_client, "medication", "[TEST] 시럽 2.5ml")
    agent.answer = dict(medication_name="시럽")
    assert run_note(rid).needs_info
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                              json={"body": "[TEST] 아침 식후"})
    assert response.status_code == 201
    agent.answer = dict(medication_dose="2.5ml", medication_time="아침 식후")
    assert run_note(rid).needs_info and agent.calls == 2
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.TEACHER)).json()["care"]
    assert detail["version"] == 2 and detail["medication_name"] == "시럽"
    assert detail["medication_time"] == "아침 식후" and detail["medication_dose"] is None


def test_a_pickup_change_uses_new_guardian_for_human_confirmation(db_client, agent):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")
    base = f"{BASE}/requests/{rid}"
    agent.answer = dict(pickup_relation="할머니")
    assert run_note(rid).needs_info
    edited = db_client.patch(base + "/care", headers=auth(seed.PARENT),
                             json={"version": 1, "pickup_guardian_id": str(seed.PARENT)})
    assert edited.status_code == 200 and edited.json()["care"]["pickup_relation"] != "할머니"
    decision = dict(version=2, decision="confirm")
    assert db_client.post(base + "/care-decisions", headers=auth(seed.TEACHER), json=decision).status_code == 422
    result = db_client.post(base + "/care-decisions", headers=auth(seed.TEACHER),
                            json=dict(decision, pickup_guardian_id=str(seed.PARENT)))
    assert result.status_code == 200 and result.json()["care"]["pickup_guardian_id"] == str(seed.PARENT)


@pytest.mark.parametrize("before,said", [({}, "빈칸"), ({"pickup_relation": "할머니"}, "할머니")])
@pytest.mark.parametrize("confirmed", [True, False])
def test_the_person_the_parent_names_later_is_the_one_shown_and_confirmed(db_client, seeded_db, agent, before, said, confirmed):
    """담임이 확인한 뒤 "이모 김영희가 가요"라고 이어 쓰면 저장만 바뀌고 화면은 확인할 때의 사람이던 것. 이모의 이름에 할머니 관계가 붙지도 않아요."""
    teacher, parent = auth(seed.TEACHER), auth(seed.PARENT)
    rid = submit(db_client, "pickup", "[TEST] 오늘 4시에 데리러 가요", **before)
    agent.answer = {}
    run_note(rid)

    def decide(version, decision="confirm"):
        return db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher, json={"decision": decision, "version": version, "pickup_check": "guardian_call"})
    if confirmed:
        assert decide(1).status_code == 200
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 이모 김영희가 가요"}).status_code == 201
    agent.answer = {"pickup_name": "김영희", "pickup_relation": "이모"}
    run_note(rid)
    shown = db_client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    row = listed(db_client, rid)
    for care in (shown["care"], row):
        assert (care["pickup_name"], care["pickup_relation"]) == ("김영희", "이모"), said
    assert shown["request"]["status"] == "received" and shown["care"]["confirmed_at"] is None  # 새 사람은 담임이 다시 확인해요
    assert decide(1).status_code == 409
    again = decide(2)
    assert again.status_code == 200 and again.json()["care"]["pickup_name"] == "김영희"
    with seeded_db.connect() as conn:
        snapshot = conn.scalar(text("SELECT detail->'pickup_snapshot' FROM events WHERE request_id=:id AND detail->>'care_decision'='confirm' ORDER BY id DESC LIMIT 1"), dict(id=rid))
    assert (snapshot["pickup_name"], snapshot["pickup_relation"]) == ("김영희", "이모")


def test_a_registered_guardian_stays_until_the_parent_or_teacher_changes_it(db_client, agent):
    """등록된 보호자를 골라 확인한 요청은 글만으로 다른 사람으로 바꾸지 않아요. 확인은 풀려서 담임이 글을 보고 다시 확인해요."""
    rid = submit(db_client, "pickup", "[TEST] 4시에 데리러 가요", pickup_guardian_id=str(seed.PARENT))
    url, teacher = f"{BASE}/requests/{rid}", auth(seed.TEACHER)
    confirm = {"decision": "confirm", "version": 1, "pickup_guardian_id": str(seed.PARENT)}
    before = db_client.post(url + "/care-decisions", headers=teacher, json=confirm).json()["care"]
    assert db_client.post(url + "/messages", headers=auth(seed.PARENT), json={"body": "[TEST] 이모 김영희가 가요"}).status_code == 201
    agent.answer = {"pickup_name": "김영희", "pickup_relation": "이모"}
    run_note(rid)
    care = db_client.get(url, headers=teacher).json()["care"]
    assert care["pickup_guardian_id"] == str(seed.PARENT) and care["pickup_name"] == before["pickup_name"]
    assert care["confirmed_at"] is None and care["version"] == 2


TWO = "[TEST] 오후 2시에 감기시럽 3ml, 오후 3시에 가루약 1포 먹여 주세요"
FIRST = {"medication_name": "감기시럽", "medication_dose": "3ml", "medication_time": "오후 2시"}


@pytest.mark.parametrize("card", [{}, FIRST])
def test_two_medicines_in_one_text_are_told_to_the_teacher(db_client, agent, card):
    """한 글에 약이 둘이면 첫 약만 칸에 들어가 담임이 약이 하나인 줄 알던 것(QA 01). 카드가 첫 약만 채워 보내 빈 칸이 없어도 읽어요."""
    rid = submit(db_client, "medication", TWO, care_date=str(datetime.now(KST).date()), **card)
    agent.answer = {**FIRST, "many_medications": True}
    run_note(rid)
    row = listed(db_client, rid)
    assert row["care_checks"] == ["medications"]
    assert [row[key] for key in FIRST] == [card.get(key) for key in FIRST]  # 한 약만 새로 적지 않고, 보호자가 보고 보낸 칸은 그대로예요


def test_one_medicine_with_nothing_to_read_changes_nothing(db_client, seeded_db, agent):
    """칸이 다 찬 약 하나는 읽어도 요청이 그대로예요."""
    rid = submit(db_client, "medication", "[TEST] 감기시럽 3ml 오후 2시에 먹여 주세요", care_date=str(datetime.now(KST).date()), **FIRST)

    def saved():
        with seeded_db.connect() as conn:
            return conn.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})
    before = saved()
    agent.answer = {"many_medications": False}
    run_note(rid)
    assert agent.calls and saved() == before and listed(db_client, rid)["version"] == 1


def test_another_medicine_in_a_later_message_does_not_mix_with_the_first(db_client, agent):
    """"감기시럽" 뒤에 "가루약 1포도요"라고 이어 쓰면 감기시럽 1포가 되지 않게, 이미 적힌 약을 같이 보고 읽어요."""
    rid = submit(db_client, "medication", "[TEST] 감기시럽 먹여 주세요", medication_name="감기시럽")
    agent.answer = {}
    run_note(rid)
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": "[TEST] 가루약 1포도 같이요"}).status_code == 201
    agent.answer = {"medication_dose": "1포", "many_medications": True}
    seen, ask = [], agent.json
    agent.json = lambda system, user: (seen.append(user), ask(system, user))[1]
    run_note(rid)
    row = listed(db_client, rid)
    assert '"filled": {"medication_name": "감기시럽"}' in " ".join(seen)
    assert (row["medication_name"], row["medication_dose"], row["care_checks"]) == ("감기시럽", None, ["medications"])


def test_a_empty_close_holds_and_saves_needs_info(seeded_db):
    care = dict(cancelled_by_parent=True, rejection=None)
    payload = dict(activities=" ", children=[dict(memo=" ", requests=[dict(type="pickup", care=care)])],
                   activity_items=[dict(text="미확정", confirmed=False)])
    result = run_note(close=care_service.close_inputs(payload))
    assert result.needs_info and [h.code for h in result.holds] == ["H5"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT h.code,r.kind FROM agent_holds h JOIN agent_reviews r USING (dispatch_id)
        """)).one() == ("H5", "needs_info")
    care["cancelled_by_parent"] = False
    payload["children"][0]["memo"] = "놀이"
    payload["activity_items"][0]["confirmed"] = True
    assert care_service.close_inputs(payload) == (True, True, True)


def test_a_care_syncs_unsent_note_and_masks_personal_evidence(db_client, seeded_db, agent):
    rid = submit(db_client, "medication", "[TEST] 점심 뒤 시럽 2.5ml 부탁드려요 010-1234-5678", medication_name="시럽")
    day = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        target = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, day, seed.TEACHER, seed.CHILD, seed.PARENT)
        source = next(r for r in ports.care(conn, seed.ORG, target, day) if r["request_id"] == rid)
        assert "[전화번호]" in source["quote"] and "010-1234" not in str(source) and "care_detail" not in source
        args = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, teacher=seed.TEACHER)
        batch = conn.scalar(text("""
            INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
            VALUES (:org,:room,current_date,:teacher) RETURNING id
        """), args)
        note = conn.scalar(text("""
            INSERT INTO daily_notes(org_id,input_id,child_id,note_date,content)
            VALUES (:org,:batch,:child,current_date,'{"items":[]}') RETURNING id
        """), dict(args, batch=batch))
        ports.care_changed(conn, seed.ORG, UUID(rid), "received")
    agent.answer = dict(medication_time="점심 뒤", medication_dose="2.5ml")
    assert run_note(rid).needs_info
    with seeded_db.connect() as conn:
        line, = conn.scalar(text("SELECT content->'items' FROM daily_notes WHERE id=:id"), dict(id=note))
        assert "시럽 2.5ml, 점심 뒤" in line["value"] and "아직 투약 완료 표시 전" in line["value"]
        assert line["source"]["request_id"] == rid
