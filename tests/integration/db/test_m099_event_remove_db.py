"""[TEST] M099(db): 원장이 일정을 내릴 때 미확인 정정 안내는 닫고, 이미 확인한 반에만 취소 안내를 남긴다."""

import pytest
from sqlalchemy import text

from agents import event_book
from app.core import db
from app.mock import seed
from app.modules.documents import correction_jobs, reply_service
from app.modules.orchestration import entry
from tests.integration import event_ledger
from tests.integration.db.test_doc_compare import BASE, headers
from tests.integration.db.test_doc_compare import upload as send
from tests.integration.db.test_pr2fix_int import design_a as design_a

PERIOD = {"from": "2032-12-01", "to": "2033-01-31"}


@pytest.fixture(autouse=True)
def setup(monkeypatch, design_a):  # noqa: F811
    event_ledger.use(monkeypatch)

    def read(data, **options):
        assert not db.holding()
        return event_ledger.read(data, **options)

    monkeypatch.setattr(event_book, "read", read)
    monkeypatch.setattr(reply_service, "correction_text", lambda name, before, after, **kw: f"{name} {before} -> {after}")
    monkeypatch.setattr(
        correction_jobs,
        "homeroom_teacher",
        lambda conn, req: seed.TEACHER if req["classroom_id"] == seed.CLASS_STAR else seed.TEACHER_OTHER,
    )


def _upload(client, *lines, rooms=()):
    return send(client, "\n".join(lines), seed.DIRECTOR, rooms, effective_from="2032-12-01")


def _confirm(client, doc, title, day, key=seed.DIRECTOR, **more):
    return client.post(
        BASE + "/calendar/events",
        headers=headers(key),
        json=dict(document_id=doc, title=title, date=day, **more),
    )


def _listed(client, key=seed.DIRECTOR):
    res = client.get(BASE + "/calendar", headers=headers(key), params=PERIOD)
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _row(client, title, date=None):
    return next(
        r for r in _listed(client)
        if r["title"] == title and r["confirmed"] and (date is None or r["date"] == date)
    )


def _move(client, doc, title, new_day, *, old_day=None, end_date=None, closed=False):
    cur = _row(client, title, old_day)
    before = dict(event_id=cur["event_id"], date=cur["date"], end_date=cur["end_date"], closed=cur["closed"])
    res = _confirm(client, doc, title, new_day, end_date=end_date, closed=closed, replaces=before)
    assert res.status_code in (200, 201), res.text
    return res.json()


def _remove(client, title, date=None):
    cur = _row(client, title, date)
    res = client.delete(f"{BASE}/calendar/events/{cur['event_id']}", headers=headers(seed.DIRECTOR))
    assert res.status_code == 204, res.text


def _sweep():
    entry.sweep(entry.datetime.now(entry.KST), "api")


def _corrections(client, teacher=seed.TEACHER):
    _sweep()
    rows = client.get(f"{BASE}/staff/reviews?size=100", headers=headers(teacher)).json()["items"]
    return [r for r in rows if r["target"]["work_type"] == "correction"]


def _confirm_review(client, item, teacher=seed.TEACHER):
    res = client.post(
        f"{BASE}/staff/reviews/{item['id']}/decisions",
        headers=headers(teacher),
        json={"version": item["version"], "action": "confirm"},
    )
    assert res.status_code == 200, res.text


def test_unconfirmed_correction_closes_when_closed_day_removed(db_client):
    doc = _upload(db_client, "- 특별방학: 2033-01-07", "- 인형극: 2033-01-07")
    assert _confirm(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-08", closed=True).status_code == 201
    assert _confirm(db_client, doc, "인형극", "2033-01-07").status_code == 201
    _move(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-11", closed=True)
    _move(db_client, doc, "인형극", "2033-01-12")
    assert len(_corrections(db_client, seed.TEACHER)) == 2
    assert len(_corrections(db_client, seed.TEACHER_OTHER)) == 2

    _remove(db_client, "특별방학")
    star = _corrections(db_client, seed.TEACHER)
    sun = _corrections(db_client, seed.TEACHER_OTHER)
    assert [r["request_preview"] for r in star] == [r["request_preview"] for r in sun]
    assert len(star) == 1 and "인형극" in star[0]["request_preview"]


def test_unconfirmed_class_event_correction_closes_and_sweep_after_remove_creates_none(db_client):
    doc = _upload(db_client, "- 별빛 눈놀이: 2033-01-05", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "별빛 눈놀이", "2033-01-05").status_code == 201
    _move(db_client, doc, "별빛 눈놀이", "2033-01-12")
    # sweep 전에 바로 내려도 뒤늦은 sweep에서 정정 안내가 생기지 않아야 한다.
    _remove(db_client, "별빛 눈놀이")
    assert _corrections(db_client, seed.TEACHER) == []


def test_confirmed_closed_day_correction_sends_cancel_notice_only_to_confirmed_room(db_client):
    doc = _upload(db_client, "- 특별방학: 2033-01-07")
    assert _confirm(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-08", closed=True).status_code == 201
    _move(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-11", closed=True)
    star_item, = _corrections(db_client, seed.TEACHER)
    assert len(_corrections(db_client, seed.TEACHER_OTHER)) == 1
    _confirm_review(db_client, star_item, seed.TEACHER)

    _remove(db_client, "특별방학")
    # 햇님반은 아직 확인 전이라 닫히고 취소 안내가 생기지 않는다.
    assert _corrections(db_client, seed.TEACHER_OTHER) == []
    # 별빛반은 이미 나간 안내가 있어 취소(정상 운영) 안내가 1건 생긴다.
    star_after = _corrections(db_client, seed.TEACHER)
    assert len(star_after) == 1
    assert "일정 취소(정상 운영)" in star_after[0]["request_preview"]


def test_confirmed_class_event_sends_cancel_notice_on_remove(db_client):
    doc = _upload(db_client, "- 별빛 눈놀이: 2033-01-05", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "별빛 눈놀이", "2033-01-05").status_code == 201
    _move(db_client, doc, "별빛 눈놀이", "2033-01-12")
    item, = _corrections(db_client, seed.TEACHER)
    _confirm_review(db_client, item, seed.TEACHER)

    _remove(db_client, "별빛 눈놀이")
    after = _corrections(db_client, seed.TEACHER)
    assert len(after) == 1
    assert "일정 취소" in after[0]["request_preview"]
    assert "정상 운영" not in after[0]["request_preview"]


def test_twice_moved_event_closes_unconfirmed_second_and_notifies_confirmed_first_room(db_client):
    doc = _upload(db_client, "- 별빛 소풍: 2033-01-05", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "별빛 소풍", "2033-01-05").status_code == 201
    _move(db_client, doc, "별빛 소풍", "2033-01-06")
    first, = _corrections(db_client, seed.TEACHER)
    _confirm_review(db_client, first, seed.TEACHER)

    _move(db_client, doc, "별빛 소풍", "2033-01-07")
    assert len(_corrections(db_client, seed.TEACHER)) == 1
    _remove(db_client, "별빛 소풍")
    after = _corrections(db_client, seed.TEACHER)
    assert len(after) == 1
    assert "일정 취소" in after[0]["request_preview"]


def test_same_title_different_date_event_chain_stays_separate(db_client):
    doc = _upload(db_client, "- 생일잔치: 2032-12-14", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "생일잔치", "2032-12-14").status_code == 201
    assert _confirm(db_client, doc, "생일잔치", "2032-12-21").status_code == 201
    _move(db_client, doc, "생일잔치", "2032-12-15", old_day="2032-12-14")
    _move(db_client, doc, "생일잔치", "2032-12-22", old_day="2032-12-21")
    assert len(_corrections(db_client, seed.TEACHER)) == 2

    _remove(db_client, "생일잔치", date="2032-12-15")
    left = _corrections(db_client, seed.TEACHER)
    assert len(left) == 1
    assert "22일" in left[0]["request_preview"]


def test_removing_unchanged_event_creates_no_cancel_notice(db_client):
    doc = _upload(db_client, "- 하루 소풍: 2033-01-10", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "하루 소풍", "2033-01-10").status_code == 201
    _remove(db_client, "하루 소풍")
    assert _corrections(db_client, seed.TEACHER) == []
