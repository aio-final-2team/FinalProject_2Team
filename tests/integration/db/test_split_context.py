"""[TEST] 한 글을 여러 요청으로 나눌 때 "그날"이 가리키는 말이 따라가는지 임시 DB에서 봐요. AI는 대역이에요."""

from types import SimpleNamespace
from uuid import UUID

import pytest

from app.modules.requests import care_read, supervisor
from tests.integration.db.test_a_reply import model, run_all
from tests.integration.db.test_care_day import BASE, TODAY, login, row, submit
from tests.integration.db.test_care_days import FIELDS, design_a as design_a
from tests.integration.db.test_care_read import Reader

MORNING = "[TEST] 1월 4일 개학날 아침에 버스 안 타고 제가 데려다줄게요."
DOSE = "그날 점심 먹고 콧물약 5ml 먹여 주세요."
ASK = "상담도 하고 싶어요. 아 맞다 그날 점심은 뭐예요?"
BODY = f"{MORNING} {DOSE} {ASK}"
DAY = dict(word="그날", means="1월 4일 개학날")


def reader(*items):
    return SimpleNamespace(json=lambda *_: dict(FIELDS, items=[dict(FIELDS, **item) for item in items]))


def part(kind, quote, *leans):
    return dict(work_type=kind, quote=quote, leans_on=list(leans))


@pytest.mark.parametrize("quote,lean,expected", [
    (ASK, DAY, "상담도 하고 싶어요. 아 맞다 그날(1월 4일 개학날) 점심은 뭐예요?"),
    (ASK, dict(word=None, means="1월 4일 개학날"), "(1월 4일 개학날) " + ASK),
    (ASK, dict(word="그날", means="1월 5일"), ASK),            # 글에 없는 말은 붙이지 않아요
    (ASK, dict(word="그 약", means="1월 4일 개학날"), ASK),     # 조각에 없는 말에도 붙이지 않아요
    (MORNING, dict(word="개학날", means="1월 4일"), MORNING),   # 조각 안에 이미 있는 말이에요
    (ASK, dict(word="그날", means=""), ASK), (ASK, "그날", ASK), (ASK, dict(word=["그날"], means="1월 4일"), ASK)])
def test_only_words_the_parent_wrote_outside_the_piece_are_carried(quote, lean, expected):
    start = BODY.index(quote)
    end = start + len(quote)
    assert supervisor.with_leans(BODY, start, end, supervisor.leans(BODY, (start, end), [part("inquiry", quote, lean)])) == expected


def test_split_requests_keep_the_day_and_split_again(db_client, seeded_db, design_a):
    """투약 글에서 나뉜 문의에 날이 따라가요. 괄호가 든 글도 다시 나누고, 칸을 읽고, 원래 글과 이어져요."""
    rid = submit(db_client, "medication", BODY).json()["request"]["id"]
    run_all(seeded_db, UUID(rid), reader(part("inquiry", MORNING), part("medication", DOSE, DAY), part("inquiry", ASK, DAY)))
    made = {row(i)["body"]: row(i) for i in design_a}
    asked = "상담도 하고 싶어요. 아 맞다 그날(1월 4일 개학날) 점심은 뭐예요?"
    assert set(made) == {MORNING, asked} and all(r["type"] == "inquiry" for r in made.values())
    assert row(rid)["body"] == BODY  # 보호자가 보낸 첫 글은 그대로예요
    shown = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent01")).json()
    assert {x["id"] for x in shown["linked"]} == {str(i) for i in design_a}
    # 한 번 더 나눠도 날이 남고, 조각 안에 이미 있는 말은 두 번 붙지 않아요
    second = "아 맞다 그날(1월 4일 개학날) 점심은 뭐예요?"
    run_all(seeded_db, made[asked]["id"], reader(part("consultation", "상담도 하고 싶어요."), part("inquiry", second, DAY)))
    with seeded_db.connect() as conn:
        from sqlalchemy import text
        spans = conn.execute(text("SELECT work_type,evidence_start,evidence_end FROM agent_dispatch WHERE incident_id=:id AND seq IS NOT NULL ORDER BY seq"),
                             dict(id=made[asked]["id"])).all()
    assert [(kind, asked[a:b].strip()) for kind, a, b in spans] == [("consultation", "상담도 하고 싶어요."), ("inquiry", second)]
    at = asked.index(second)
    assert supervisor.leans(asked, (at, len(asked)), [part("inquiry", second, DAY)]) == []


def test_fields_are_read_from_text_with_the_added_words():
    """칸은 글자 그대로인 값만 받아요. 괄호가 끼어도 약·양·때를 읽어요."""
    values = care_read.propose("medication", "그날(1월 4일 개학날) 점심 먹고 콧물약 5ml 먹여 주세요.",
                               ["medication_name", "medication_dose", "medication_time", "care_date"],
                               Reader(dict(medication_name="콧물약", medication_dose="5ml", medication_time="점심 먹고", care_date=str(TODAY()))), sent=TODAY())
    assert values == dict(medication_name="콧물약", medication_dose="5ml", medication_time="점심 먹고", care_date=TODAY())


def test_care_split_from_an_inquiry_carries_the_day(db_client, seeded_db, design_a):
    trip, ride = "[TEST] 1월 8일에 숲체험 가는 거 맞죠?", "그날은 할머니가 4시에 데리러 가세요."
    rid = submit(db_client, "inquiry", f"{trip} {ride}").json()["request"]["id"]
    run_all(seeded_db, UUID(rid), reader(part("inquiry", trip), part("pickup", ride, dict(word="그날", means="1월 8일"))))
    pickup, = [row(i) for i in design_a]
    assert pickup["type"] == "pickup" and pickup["body"] == "그날(1월 8일)은 할머니가 4시에 데리러 가세요."


@pytest.mark.parametrize("quoted,expected", [("오후 4시", "16:00"), ("4시", None), (None, None)])
def test_a_pickup_in_a_medicine_text_keeps_its_day_time_and_person(db_client, seeded_db, design_a, quoted, expected):
    """투약에 이어 쓴 귀가는 "그날"이라는 말이 없어도 앞의 날을 잇고, 또렷한 시각은 칸에 들어가요. 보호자 화면에는 따로 접수된 것이 모두 보여요."""
    dose, ride, talk = "[TEST] 1월 4일 점심 후 1시 감기약 3ml 먹이고", f"{quoted or '오후 4시'} 이모 이가영에게 하원시켜 주세요.", "그리고 선생님과 대면 상담 예약도 부탁해요."
    rid = submit(db_client, "medication", f"{dose} {ride} {talk}").json()["request"]["id"]
    run_all(seeded_db, UUID(rid), reader(part("medication", dose), dict(part("pickup", ride, dict(word=None, means="1월 4일")),
                                                                        pickup_relation="이모", pickup_time=quoted), part("consultation", talk)))
    pickup, = [row(i) for i in design_a if row(i)["type"] == "pickup"]
    assert pickup["body"] == f"(1월 4일) {ride}" and pickup["care_detail"]["pickup_time"] == expected
    linked = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent01")).json()["linked"]
    assert {(x["type"], x["why"]) for x in linked} == {("pickup", "split"), ("consultation", "split")}


def test_the_writer_knows_the_day_even_when_the_earlier_piece_is_private(db_client, seeded_db, design_a, monkeypatch):
    """한 요청 안에서 앞 조각이 투약이면 그 글은 주지 않고, 이 질문이 기대는 날만 줘요."""
    from agents.graphs import answer

    seen = []
    model(monkeypatch, lambda _: seen.append(answer.related_questions.get()) or dict(text="", evidence=[], no_evidence=True))
    care, ask = "[TEST] 1월 4일에 콧물약 5ml 먹여 주세요.", "그날 점심은 뭐예요?"
    rid = submit(db_client, "inquiry", f"{care} {ask}").json()["request"]["id"]
    run_all(seeded_db, UUID(rid), reader(part("medication", care), part("inquiry", ask, dict(word="그날", means="1월 4일"))))
    assert seen and all(related == ("1월 4일",) for related in seen)


def test_a_sibling_copy_never_turns_the_other_childs_medicine_into_its_own(db_client, seeded_db, design_a):
    """하늘의 약과 두 아이의 귀가를 함께 적은 글이 형제 요청에 통째로 복사돼요. AI가 복사본에서 하늘의 약을 떼어 내도
    형제 이름의 투약은 생기지 않아요. 형제에게 따로 부탁한 약은 처음 요청이 접수하고, 나중에 형제 요청에 쓴 말은 그대로 나눠요."""
    from app.core.db import transaction
    from app.mock import seed
    first = UUID(str(seed.demo_id("503")))
    dose, own, ride = "[TEST] 노을이 감기약 5ml 점심에 먹여 주세요.", "바다는 콧물약 3ml 먹여 주세요.", "둘 다 4시에 할머니가 데리러 가요."
    rid = submit(db_client, "pickup", f"{dose} {own} {ride}", who="parent02", child=first).json()["request"]["id"]
    with transaction() as conn:
        copy = care_read.copy_to_sibling(conn, row(rid), row(rid)["care_detail"], seed.CHILD_OTHER)["id"]
    parts = part("medication", dose), part("medication", own), part("pickup", ride)
    run_all(seeded_db, copy, reader(*parts))
    assert design_a == []
    run_all(seeded_db, UUID(rid), reader(*parts))
    assert {(row(i)["type"], row(i)["body"], row(i)["child_id"]) for i in design_a} == {("medication", dose, first), ("medication", own, first)}
    # 형제 요청에 보호자가 이어 쓴 말은 그 아이에게 한 부탁이에요. 그대로 나눠요
    more = "[TEST] 비타민도 한 알 점심에 먹여 주세요."
    sent = db_client.post(f"{BASE}/requests/{copy}/messages", headers=login(db_client, "parent02"), json=dict(body=more))
    assert sent.status_code == 201, sent.text
    run_all(seeded_db, copy, reader(part("medication", more)))
    assert [(row(i)["body"], row(i)["child_id"]) for i in design_a[2:]] == [(more, seed.CHILD_OTHER)]


@pytest.mark.parametrize("who,made", [("parent01", 0), ("teacher01", 1)])
def test_nothing_is_split_from_a_request_the_parent_already_cancelled(db_client, seeded_db, design_a, monkeypatch, who, made):
    """나누는 사이에 보호자가 취소하면 나뉜 요청도 답장 카드도 만들지 않아요. 선생님이 약을 돌려보냈을 때는 섞인 질문이 남아요."""
    from sqlalchemy import text
    from app.modules.requests import commands
    rid = submit(db_client, "medication", f"{DOSE} {ASK}").json()["request"]["id"]
    split = commands.create_care_split

    def stopped(*args):
        path, body = ("cancel", None) if who == "parent01" else ("care-decisions", dict(decision="reject", version=1, reason_text="[TEST] 약이 안 왔어요"))
        done = db_client.post(f"{BASE}/requests/{rid}/{path}", headers=login(db_client, who), json=body)
        assert done.status_code == 200, done.text
        return split(*args)

    monkeypatch.setattr(commands, "create_care_split", stopped)
    run_all(seeded_db, UUID(rid), reader(part("medication", DOSE), part("inquiry", ASK)))
    assert len(design_a) == made and row(rid)["status"] == "rejected"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE client_request_id LIKE 'care-split:%'")) == made
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id AND status NOT IN ('rejected','done')"), dict(id=rid)) == 0


@pytest.mark.parametrize("offset", [None, 0, 9])
def test_split_without_a_carried_day_requires_a_date_when_parent_picked_one(db_client, seeded_db, design_a, offset):
    """날 잇기가 빠져도 보호자가 고른 날을 오늘 하원으로 바꾸지 않는다. 날 없는 글은 오늘이다."""
    from datetime import timedelta
    from tests.integration.db.test_care_day import decide

    day = TODAY() + timedelta(days=offset or 0)
    dose = "[TEST] 1월 8일 점심 먹고 콧물약 5ml 먹여 주세요." if offset is not None else "[TEST] 점심 먹고 콧물약 5ml 먹여 주세요."
    ride = "오후 4시에 이모 김영희가 하원시켜 주세요."
    fields = dict(care_date=str(day)) if offset is not None else {}
    rid = submit(db_client, "medication", f"{dose} {ride}", **fields).json()["request"]["id"]
    run_all(seeded_db, UUID(rid), reader(part("medication", dose), part("pickup", ride)))
    pickup, = [row(i) for i in design_a if row(i)["type"] == "pickup"]
    # 분리된 글에 날짜가 없어 AI도 none이라고 답하는 경우를 재현한다.
    run_all(seeded_db, pickup["id"], Reader(dict(pickup_name="김영희", pickup_relation="이모", care_date="none")))
    pickup = row(pickup["id"])
    if offset is not None:
        assert pickup["care_date"] is None
        assert "date" in pickup["care_detail"]["care_checks"]
        from tests.integration.db.test_care_read import listed
        listed_pickup = listed(db_client, str(pickup["id"]))
        assert listed_pickup["date_unclear"] is True
        detail = db_client.get(f"{BASE}/requests/{pickup['id']}", headers=login(db_client, "parent01")).json()
        assert detail["care"]["care_date"] is None and detail["care"]["date_unclear"] is True
        mine = db_client.get(BASE + "/requests", headers=login(db_client, "parent01")).json()["items"]
        assert next(r for r in mine if r["id"] == str(pickup["id"]))["care_date"] is None
        result = decide(db_client, str(pickup["id"]), "confirm", version=1, pickup_check="guardian_call")
        assert result.status_code == 422
        assert result.json()["error"]["details"]["field"] == "care_date"
    else:
        assert pickup["care_date"] == TODAY()
        assert "date" not in pickup["care_detail"].get("care_checks", [])


@pytest.mark.parametrize("leans,read_offset", [(False, 12), (True, 9)])
def test_split_date_is_decided_from_its_own_text_not_the_medicine_screen(db_client, seeded_db, design_a, leans, read_offset):
    """투약 화면 날은 하원에 복사하지 않는다. 원문에 있던 하원 날/이어 읽은 날을 AI가 읽으면 확인할 수 있다."""
    from datetime import timedelta
    from tests.integration.db.test_care_day import decide
    from tests.integration.db.test_care_read import listed

    dose = "[TEST] 1월 8일 점심 먹고 콧물약 5ml 먹여 주세요."
    ride = "오후 4시에 이모 김영희가 하원시켜 주세요." if leans else "1월 11일 오후 4시에 이모 김영희가 하원시켜 주세요."
    chosen = TODAY() + timedelta(days=9)
    rid = submit(db_client, "medication", f"{dose} {ride}", care_date=str(chosen)).json()["request"]["id"]
    lean = [dict(word=None, means="1월 8일")] if leans else []
    run_all(seeded_db, UUID(rid), reader(part("medication", dose), part("pickup", ride, *lean)))
    pickup, = [row(i) for i in design_a if row(i)["type"] == "pickup"]
    assert pickup["care_date"] is None
    read_day = TODAY() + timedelta(days=read_offset)
    run_all(seeded_db, pickup["id"], Reader(dict(pickup_name="김영희", pickup_relation="이모", care_date=str(read_day))))
    assert row(pickup["id"])["care_date"] == read_day
    assert listed(db_client, str(pickup["id"]))["date_unclear"] is False
    assert decide(db_client, str(pickup["id"]), "confirm", pickup_check="guardian_call").status_code == 200
