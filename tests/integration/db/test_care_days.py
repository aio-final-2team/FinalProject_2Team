"""[TEST] 여러 날 투약·귀가는 날마다 하나씩 접수되고, 글에 섞인 질문·급한 말은 한 번만 처리돼요."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.orchestration import entry
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import model, run_all
from tests.integration.db.test_care_day import BASE, TODAY, login, row, submit

ASK = "[TEST] 3일간 감기약 먹여 주세요."
QUESTION = "[TEST] 항생제랑 같이 먹어도 괜찮을까요?"
FIELDS = dict(risk_level="normal", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None)


@pytest.fixture
def design_a(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    queued = []
    monkeypatch.setattr(entry, "run_care_soon", queued.append)
    model(monkeypatch, lambda _: dict(text="", evidence=[], no_evidence=True))
    return queued


def reader(*parts, **whole):
    """감독 AI 대역. 부를 때마다 세고, 글을 (종류, 인용)으로 나눠요."""
    calls = []
    def json(*_):
        calls.append(1)
        return dict(FIELDS, **whole, items=[dict(FIELDS, **whole, work_type=kind, quote=quote) for kind, quote in parts])
    return SimpleNamespace(json=json, calls=calls)


def send_days(client, body=ASK, days=(0, 1, 3), **fields):
    sent = submit(client, "medication", body, care_dates=[str(TODAY() + timedelta(days=n)) for n in days], **fields)
    assert sent.status_code in (200, 202), sent.text
    first = sent.json()["request"]["id"]
    shown = client.get(f"{BASE}/requests/{first}", headers=login(client, "parent01")).json()
    return [first, *(x["id"] for x in shown["linked"])], shown


def count(engine, sql, **values):
    with engine.connect() as conn:
        return conn.scalar(text(sql), dict(o=seed.ORG, **values))


SPLIT = "SELECT count(*) FROM requests WHERE org_id=:o AND client_request_id LIKE 'care-split:%'"
REPORTS = "SELECT count(*) FROM agent_reviews WHERE org_id=:o AND kind='director_report' AND incident_id=ANY(CAST(:ids AS uuid[]))"


def test_each_day_gets_its_own_request_and_sending_twice_adds_nothing(db_client, seeded_db):
    days = [str(TODAY() + timedelta(days=n)) for n in (0, 1, 3)]
    ids, shown = send_days(db_client, medication_dose="5ml", client_request_id="test-days-0001")
    assert [str(row(i)["care_date"]) for i in ids] == days
    assert {row(i)["care_detail"]["medication_dose"] for i in ids} == {"5ml"}
    assert [(x["care_date"], x["why"], x["status"]) for x in shown["linked"]] == [(d, "day", "received") for d in days[1:]]
    again, _ = send_days(db_client, medication_dose="5ml", client_request_id="test-days-0001")
    assert again == ids
    middle = db_client.get(f"{BASE}/requests/{ids[1]}", headers=login(db_client, "parent01")).json()["linked"]
    assert [x["id"] for x in middle] == [ids[0], ids[2]]
    # 담임 알림은 첫날 하나예요
    assert count(seeded_db, "SELECT count(*) FROM notifications WHERE org_id=:o AND request_id=ANY(CAST(:ids AS uuid[]))", ids=ids) == 1


@pytest.mark.parametrize("fields", [dict(care_dates=[str(TODAY()), str(TODAY() + timedelta(days=32))]),
                                    dict(care_dates=[str(TODAY())], care_date=str(TODAY()))])
def test_days_out_of_range_or_given_twice_are_refused_as_a_whole(db_client, seeded_db, fields):
    before = count(seeded_db, "SELECT count(*) FROM requests WHERE org_id=:o")
    assert submit(db_client, "medication", ASK, **fields).status_code == 422
    assert count(seeded_db, "SELECT count(*) FROM requests WHERE org_id=:o") == before


def test_a_question_in_the_text_becomes_one_inquiry_for_all_days(db_client, seeded_db, design_a):
    ids, _ = send_days(db_client, f"{ASK} {QUESTION}")
    ai = reader(("medication", ASK), ("inquiry", QUESTION))
    for rid in ids:
        run_all(seeded_db, UUID(rid), ai)
    assert count(seeded_db, SPLIT) == 1 and len(design_a) == 1
    assert row(design_a[0])["body"] == QUESTION
    shown = db_client.get(f"{BASE}/requests/{ids[0]}", headers=login(db_client, "parent01")).json()
    split, = [x for x in shown["linked"] if x["why"] == "split"]
    assert split["id"] == str(design_a[0]) and split["type"] == "inquiry" and split["message_id"] == shown["messages"][0]["id"]
    assert [row(i)["status"] for i in ids] == ["received"] * 3
    with seeded_db.connect() as conn:  # 둘째 날부터도 그날 케어 할 일은 남아요
        assert all([d["work_type"] for d in dispatches(conn, UUID(i)) if d["seq"]] == ["medication"] for i in ids[1:])


@pytest.mark.parametrize("added,parts,whole,inquiries,reports", [
    ("[TEST] 양은 5ml이에요. " + QUESTION, (("medication", "[TEST] 양은 5ml이에요."), ("inquiry", QUESTION)), {}, 1, 0),
    ("[TEST] 그 약 먹고 지금 숨쉬기 힘들어해요.", (("medication", "[TEST] 그 약 먹고 지금 숨쉬기 힘들어해요."),),
     dict(risk_level="urgent", urgency="urgent", risk_category="child_safety"), 0, 1)])
def test_added_words_reach_every_open_day_but_are_handled_once(db_client, seeded_db, design_a, added, parts, whole, inquiries, reports):
    ids, _ = send_days(db_client)
    for rid in ids:
        run_all(seeded_db, UUID(rid), reader(("medication", ASK)))
    parent = login(db_client, "parent01")
    assert db_client.post(f"{BASE}/requests/{ids[2]}/cancel", headers=parent).status_code == 200
    sent = db_client.post(f"{BASE}/requests/{ids[0]}/messages", headers=parent, json=dict(body=added, all_days=True))
    assert sent.status_code == 201, sent.text
    texts = [[m["body"] for m in db_client.get(f"{BASE}/requests/{i}", headers=parent).json()["messages"]] for i in ids]
    assert texts == [[ASK, added], [ASK, added], [ASK]]  # 취소한 날에는 붙지 않아요
    for rid in ids[:2]:
        run_all(seeded_db, UUID(rid), reader(*parts, **whole))
    assert count(seeded_db, SPLIT) == inquiries
    assert count(seeded_db, REPORTS, ids=ids) == reports


def test_words_added_to_one_day_alone_are_still_read(db_client, seeded_db, design_a):
    """요청 탭에서 둘째 날 요청에만 쓴 질문은 복사가 아니라서 그대로 문의가 돼요."""
    ids, _ = send_days(db_client, days=(0, 1))
    for rid in ids:
        run_all(seeded_db, UUID(rid), reader(("medication", ASK)))
    db_client.post(f"{BASE}/requests/{ids[1]}/messages", headers=login(db_client, "parent01"), json=dict(body=QUESTION))
    run_all(seeded_db, UUID(ids[1]), reader(("inquiry", QUESTION)))
    assert count(seeded_db, SPLIT) == 1


def test_a_sibling_copy_does_not_ask_the_same_question_again(db_client, seeded_db, design_a):
    from app.core.db import transaction
    from app.modules.requests import care_read
    noeul = UUID(str(seed.demo_id("503")))
    rid = submit(db_client, "medication", f"{ASK} {QUESTION}", who="parent02", child=noeul).json()["request"]["id"]
    with transaction() as conn:
        copy = care_read.copy_to_sibling(conn, row(rid), row(rid)["care_detail"], seed.CHILD_OTHER)
    for target in (UUID(rid), copy["id"]):
        run_all(seeded_db, target, reader(("medication", ASK), ("inquiry", QUESTION)))
    assert count(seeded_db, SPLIT) == 1


def test_a_filled_card_is_read_once_and_the_sibling_gets_every_day(db_client, seeded_db, design_a):
    """카드에서 칸이 다 찬 여러 날 부탁은 첫날만 읽어요. 같이 부탁한 형제 칸은 날마다 생기고 알림은 하나예요."""
    noeul, bada = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER
    body = "[TEST] 노을이랑 바다 둘 다 3일간 점심 먹고 감기약 5ml 먹여 주세요"
    days = [str(TODAY() + timedelta(days=n)) for n in (0, 1, 3)]
    rid = submit(db_client, "medication", body, who="parent02", child=noeul, care_dates=days, medication_name="감기약",
                 medication_dose="5ml", medication_time="점심 먹고").json()["request"]["id"]
    shown = db_client.get(f"{BASE}/requests/{rid}", headers=login(db_client, "parent02")).json()
    read = []

    def answer(system, user):
        if "for_children" not in system:
            return dict(FIELDS, items=[dict(FIELDS, work_type="medication", quote=body)])
        read.append(1)
        return dict(for_children=["노을", "바다"], other_child=False)
    for target in (rid, *(x["id"] for x in shown["linked"])):
        run_all(seeded_db, UUID(target), SimpleNamespace(json=answer))
    assert len(read) == 1
    with seeded_db.connect() as conn:
        made = conn.execute(text("SELECT id,care_date,care_detail FROM requests WHERE child_id=:c AND body=:b ORDER BY care_date"),
                            dict(c=bada, b=body)).all()
    assert [str(m.care_date) for m in made] == days and {m.care_detail["medication_dose"] for m in made} == {"5ml"}
    assert count(seeded_db, "SELECT count(*) FROM notifications WHERE org_id=:o AND request_id=ANY(CAST(:ids AS uuid[]))",
                 ids=[str(m.id) for m in made]) == 1


def test_two_medicines_over_days_are_read_once_and_marked_on_every_day(db_client, seeded_db, design_a):
    """칸이 다 찬 여러 날 부탁은 첫날만 글을 읽고, 약이 둘 이상이라는 표시는 날마다 남아요."""
    body = "[TEST] 사흘 동안 2시에 감기시럽 3ml, 3시에 가루약 1포 먹여 주세요"
    ids, _ = send_days(db_client, body, medication_name="감기시럽", medication_dose="3ml", medication_time="2시")
    read = []

    def answer(system, user):
        if "many_medications" not in system:
            return dict(FIELDS, items=[dict(FIELDS, work_type="medication", quote=body)])
        read.append(1)
        return dict(many_medications=True, for_children=[], other_child=False)
    for target in ids:
        run_all(seeded_db, UUID(target), SimpleNamespace(json=answer))
    assert len(read) == 1 and all(row(i)["care_detail"]["care_checks"] == ["medications"] for i in ids)


def test_the_server_path_takes_the_new_fields_and_starts_every_day_at_once(db_client, seeded_db, design_a, monkeypatch):
    """실제 서버는 요청 모듈을 backend.RequestActions로 감싸 불러요. 새 칸을 받고, 다른 날도 5분 점검을 기다리지 않고 시작해요."""
    from app import backend
    from app.core import jobs

    started = []
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.setattr(jobs, "dispatch", lambda job, key, _: started.append(str(key)))
    ids, _ = send_days(db_client)
    assert started == [ids[0], *sorted(ids[1:])]
    parent = login(db_client, "parent01")
    assert db_client.post(f"{BASE}/requests/{ids[2]}/cancel", headers=parent).status_code == 200
    for body, days in (dict(body="[TEST] 5ml이에요", all_days=True), ids[:2]), (dict(body="[TEST] 이날만요"), ids[:1]):
        started.clear()
        sent = db_client.post(f"{BASE}/requests/{ids[0]}/messages", headers=parent, json=body)
        assert sent.status_code == 201 and started == days, sent.text
