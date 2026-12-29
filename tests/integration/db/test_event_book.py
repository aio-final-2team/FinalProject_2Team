"""[TEST] AI가 옮긴 일정은 사람이 확인하기 전까지 학부모에게 안 가고, 다르게 적힌 날은 사람이 고른 쪽만 남는다."""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import text

from agents import event_book
from app.core import db
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations.slots import find_consult_slots
from app.modules.documents import calendar
from tests.integration import event_ledger
from tests.integration.db.test_doc_compare import BASE, choose, headers, show, tasks
from tests.integration.db.test_doc_compare import upload as send
from tests.integration.db.test_pr2fix_int import design_a as design_a

PERIOD = {"from": "2032-12-01", "to": "2033-01-31"}


@pytest.fixture(autouse=True)
def reader(monkeypatch, design_a):  # noqa: F811
    event_ledger.use(monkeypatch)

    def read(data, **options):
        assert not db.holding()  # AI를 기다리는 동안 DB 연결을 쥐지 않는다
        return event_ledger.read(data, **options)
    monkeypatch.setattr(event_book, "read", read)


def upload(client, *lines, key=seed.DIRECTOR, rooms=(), **options):
    return send(client, "\n".join(lines), key, rooms, **{"effective_from": "2032-12-01"} | options)


def listed(client, key=seed.TEACHER):
    response = client.get(BASE + "/calendar", headers=headers(key), params=PERIOD)
    assert response.status_code == 200, response.text
    return response.json()


def days(client, key=seed.TEACHER):
    return [(row["title"], row["date"], row["confirmed"]) for row in listed(client, key)["items"]]


def confirm(client, doc, title, day, key=seed.DIRECTOR, **more):
    return client.post(BASE + "/calendar/events", headers=headers(key), json=dict(document_id=doc, title=title, date=day, **more))


def lines(client, doc):
    return [(row["title"], row["date"], row["status"]) for row in show(client, doc)["event_review"]["rows"]]


def test_closed_day_in_a_rule_book_is_asked_first_and_blocks_only_consultations(db_client):
    doc = upload(db_client, "- 개원기념 휴원: 2032-12-22", "- 소방 훈련: 2032-12-14", doc_type="policy")
    upload(db_client, "- 개원기념일 휴원: 2032-12-22", doc_type="menu")
    task, = tasks(db_client)  # 두 자료가 같은 날을 쉬는 날로 적어도 한 번만 묻는다
    assert (task["kind"], task["id"], task["what"], task["date"], task["end_date"]) == ("closed", doc, "개원기념 휴원", "2032-12-22", None)
    now = datetime.combine(date(2032, 12, 20), time(9), KST)
    with transaction() as conn:
        assert calendar.closed_spans(conn, seed.ORG) == []
        assert find_consult_slots(conn, seed.TEACHER, date(2032, 12, 21), org_id=seed.ORG, now=now)
        assert not find_consult_slots(conn, seed.TEACHER, date(2032, 12, 22), org_id=seed.ORG, now=now)
    assert listed(db_client, seed.PARENT)["items"] == [] and "2032-12-22" not in listed(db_client)["closed_days"]
    assert confirm(db_client, doc, "개원기념 휴원", "2032-12-22", seed.TEACHER, closed=True).status_code == 403
    assert confirm(db_client, doc, "개원기념 휴원", "2032-12-22", closed=True).status_code == 201
    assert tasks(db_client) == [] and "2032-12-22" in listed(db_client, seed.PARENT)["closed_days"]


def test_two_days_for_one_event_wait_for_a_choice(db_client):
    old = upload(db_client, "- 재롱잔치: 2032-12-17", "- 소방 훈련: 2032-12-10")
    assert confirm(db_client, old, "재롱잔치", "2032-12-17").status_code == 201
    new = upload(db_client, "- 재롱잔치: 2032-12-18", "- 소방 훈련: 2032-12-10")
    row = next(r for r in listed(db_client)["items"] if r["title"] == "재롱잔치")
    item, = show(db_client, new)["conflicts"]
    assert row["conflict_dates"] == ["2032-12-17", "2032-12-18"] and row["conflict_group_id"] == item["id"]
    seen = listed(db_client, seed.PARENT)
    assert seen["items"] == [] and [e["title"] for e in seen["checking"]] == ["재롱잔치"]
    assert len([r for r in listed(db_client)["items"] if r["title"] == "소방 훈련"]) == 1  # 같은 날이면 자료가 둘이어도 한 줄
    assert choose(db_client, new, item["id"], "new").status_code == 200
    assert days(db_client) == [("소방 훈련", "2032-12-10", False), ("재롱잔치", "2032-12-18", True)]
    seen = listed(db_client, seed.PARENT)
    assert [r["date"] for r in seen["items"]] == ["2032-12-18"] and seen["checking"] == []


def test_confirming_one_day_in_the_calendar_is_the_same_choice(db_client):
    rooms = [seed.CLASS_STAR]
    old, new = (upload(db_client, f"- 숲소풍: 2032-12-{day}", rooms=rooms) for day in (14, 15))
    whole = [upload(db_client, f"- 재롱잔치: 2032-12-{day}") for day in (17, 18)]
    # 원 전체 자료의 엇갈림은 원장이 고른다. 담임이 달력에서 한쪽만 확인해 넘어가지 못한다
    assert confirm(db_client, whole[1], "재롱잔치", "2032-12-18", seed.TEACHER).status_code == 403
    assert confirm(db_client, new, "숲소풍", "2032-12-15", seed.TEACHER).status_code == 201
    assert show(db_client, old)["conflicts"][0]["choice"] == "new"
    assert days(db_client) == [("숲소풍", "2032-12-15", True), ("재롱잔치", "2032-12-17", False), ("재롱잔치", "2032-12-18", False)]


def test_changing_a_day_twice_leaves_only_the_latest_correction(db_client, seeded_db, monkeypatch):
    """확정한 날을 두 번 고치면 담임 할 일에는 마지막 정정만 남는다. 같은 자료·같은 날의 다른 행사 정정은 그대로다."""
    from app.modules.documents import correction_jobs, reply_service

    monkeypatch.setattr(reply_service, "correction_text", lambda name, before, after, **kw: f"{name} {before} 아니라 {after}")
    monkeypatch.setattr(correction_jobs, "homeroom_teacher", lambda conn, req: seed.TEACHER)
    doc = upload(db_client, "- 숲소풍: 2032-12-14", "- 인형극: 2032-12-14", rooms=[seed.CLASS_STAR])

    def move(title, day):
        row = next(r for r in listed(db_client)["items"] if r["title"] == title)
        before = dict(event_id=row["event_id"], date=row["date"], end_date=row["end_date"], closed=row["closed"])
        done = confirm(db_client, doc, title, day, replaces=before)
        assert done.status_code in (200, 201), done.text

    def notices():
        from app.modules.orchestration import entry
        entry.sweep(entry.datetime.now(entry.KST), "api")
        rows = db_client.get(f"{BASE}/staff/reviews?size=100", headers=headers(seed.TEACHER)).json()["items"]
        return sorted(r["request_preview"] for r in rows if r["target"]["work_type"] == "correction")

    for title in ("숲소풍", "인형극"):
        assert confirm(db_client, doc, title, "2032-12-14").status_code == 201
    move("숲소풍", "2032-12-15")
    move("인형극", "2032-12-15")
    first = notices()
    assert len(first) == 2
    move("숲소풍", "2032-12-16")
    left = notices()
    assert len(left) == 2 and first[1] in left  # 인형극 정정은 남는다
    assert [t for t in left if "숲소풍" in t][0].endswith("16일(목)")


def test_both_keeps_two_events_apart_even_after_reading_again(db_client, seeded_db):
    first, second = (upload(db_client, f"- 생일잔치: 2032-12-{day}") for day in (14, 21))
    item, = show(db_client, second)["conflicts"]
    assert choose(db_client, second, item["id"], "both").status_code == 200
    third = upload(db_client, "- 생일잔치: 2032-12-21", "케이크는 원에서 준비해요.")
    once = {row["date"]: row["occasion"] for row in listed(db_client)["items"]}
    assert len(set(once.values())) == 2 and third  # 갈라 둔 두 행사와 다 닮은 자료가 와도 다시 합치지 않는다
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_dispatch SET status='failed' WHERE source_kind='event_read' AND source_id=:doc"), dict(doc=second))
    again = db_client.post(f"{BASE}/documents/{second}/comparison", headers=headers(seed.DIRECTOR))
    assert again.status_code == 202, again.text
    assert days(db_client) == [("생일잔치", "2032-12-14", True), ("생일잔치", "2032-12-21", True)]
    assert first and not [t for t in tasks(db_client) if t["kind"] == "choose"]


def weekly(monkeypatch, *when):
    """매주 화요일에 하는 일을 기간과 요일로 옮긴 답."""
    monkeypatch.setattr(event_book, "read", lambda data, **_: ([event_book.Event(
        id=1, name="숲 체험", name_line=1, kind="event", first="2032-12-07", when="2032-12-07", when_line=1, last="2032-12-21",
        last_text="2032-12-21", weekdays=["화"])], {ref: 1 for ref, *_ in data["date_refs"]}, []))
    monkeypatch.setattr(event_book, "special", lambda weekly, **_: {w["id"]: True for w in weekly})


def test_weekly_event_is_one_line_to_confirm_or_remove(db_client, monkeypatch):
    weekly(monkeypatch)
    doc = upload(db_client, "숲 체험은 매주 화요일(2032-12-07 ~ 2032-12-21)", rooms=[seed.CLASS_STAR])
    row, = show(db_client, doc)["event_review"]["rows"]
    assert (row["date"], row["last_date"], row["weekdays"]) == ("2032-12-07", "2032-12-21", ["화"])
    assert confirm(db_client, doc, "숲 체험", "2032-12-07", seed.TEACHER).status_code == 201
    assert days(db_client) == [("숲 체험", f"2032-12-{day}", True) for day in ("07", "14", "21")]
    other = upload(db_client, "숲 체험은 화요일마다(2032-12-07 ~ 2032-12-21)", rooms=[seed.CLASS_SUN])
    row, = show(db_client, other)["event_review"]["rows"]
    assert db_client.delete(f"{BASE}/calendar/events/{row['id']}", headers=headers(seed.DIRECTOR)).status_code == 204
    assert lines(db_client, other) == [] and len(days(db_client)) == 3


def test_new_version_asks_only_what_changed(db_client):
    old = upload(db_client, "- 숲소풍: 2032-12-14", "- 재롱잔치: 2032-12-17", "- 산타 잔치: 2032-12-24")
    for title, day in (("숲소풍", "14"), ("재롱잔치", "17"), ("산타 잔치", "24")):
        assert confirm(db_client, old, title, f"2032-12-{day}").status_code == 201
    new = upload(db_client, "- 숲소풍: 2032-12-14", "- 재롱잔치: 2032-12-18", replaces_document_id=old)
    assert days(db_client, seed.PARENT) == [("숲소풍", "2032-12-14", True), ("재롱잔치", "2032-12-17", True), ("산타 잔치", "2032-12-24", True)]
    rows = {row["title"]: row for row in show(db_client, new)["event_review"]["rows"]}
    assert (rows["숲소풍"]["status"], rows["숲소풍"]["before"], rows["숲소풍"]["missing"]) == ("confirmed", None, False)
    assert rows["재롱잔치"]["before"]["date"] == "2032-12-17" and rows["산타 잔치"]["missing"]
    assert [(t["kind"], t["id"]) for t in tasks(db_client)] == [("events", new)]
    assert confirm(db_client, new, "재롱잔치", "2032-12-18", replaces=rows["재롱잔치"]["before"]).status_code == 201
    assert db_client.delete(f"{BASE}/calendar/events/{rows['산타 잔치']['id']}", headers=headers(seed.DIRECTOR)).status_code == 204
    assert days(db_client, seed.PARENT) == [("숲소풍", "2032-12-14", True), ("재롱잔치", "2032-12-18", True)] and tasks(db_client) == []


def test_unclear_date_waits_for_a_person_and_reaches_the_homeroom(db_client, seeded_db):
    doc = upload(db_client, "- 졸업식: 2032-12-17(목)", rooms=[seed.CLASS_STAR])
    row, = show(db_client, doc)["event_review"]["rows"]
    assert row["status"] == "unread" and "요일" in row["reason"] and "졸업식" in row["quote"]
    assert days(db_client) == [] and tasks(db_client) == []  # 반 자료는 담임 몫이라 원장 할 일에 없다
    with seeded_db.connect() as conn:
        assert conn.scalars(text("SELECT recipient_id FROM notifications WHERE dedupe_key LIKE 'event_read:%'")).all() == [seed.TEACHER]
    assert confirm(db_client, doc, "졸업식", "2032-12-16", seed.TEACHER, replaces=dict(event_id=row["id"], date=row["date"])).status_code == 201
    assert days(db_client) == [("졸업식", "2032-12-16", True)] and lines(db_client, doc) == [("졸업식", "2032-12-16", "confirmed")]
    whole = upload(db_client, "- 졸업식: 2032-12-17(목)", "꽃다발은 원에서 준비해요.")
    assert [(t["kind"], t["id"]) for t in tasks(db_client)] == [("events", whole)]


def test_failed_reading_is_shown_and_retried_with_the_comparison(db_client, monkeypatch):
    first = upload(db_client, "- 재롱잔치: 2032-12-17")
    works = event_book.read
    monkeypatch.setattr(event_book, "read", lambda data, **_: (_ for _ in ()).throw(TimeoutError()))
    second = upload(db_client, "- 재롱잔치: 2032-12-18")
    found = show(db_client, second)
    assert (found["event_review"]["state"], found["comparison"]) == ("failed", "failed")
    assert [(t["kind"], t["id"]) for t in tasks(db_client)] == [("retry", second)]
    monkeypatch.setattr(event_book, "read", works)
    assert db_client.post(f"{BASE}/documents/{second}/comparison", headers=headers(seed.DIRECTOR)).status_code == 202
    found = show(db_client, second)
    assert (found["event_review"]["state"], found["comparison"], found["open_conflicts"]) == ("ready", "done", 1)
    assert show(db_client, first)["open_conflicts"] == 1


def test_past_events_ask_nothing(db_client):
    past = (datetime.now(KST).date() - timedelta(days=3)).isoformat()
    doc = upload(db_client, f"- 휴원: {past}", effective_from=past)
    assert show(db_client, doc)["event_review"] == {"state": "empty", "rows": [], "unread_pages": [], "partial_pages": []} and tasks(db_client) == []
