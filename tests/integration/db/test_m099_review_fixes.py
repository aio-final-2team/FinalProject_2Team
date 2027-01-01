"""[TEST] M099 검토 지적(1·5·10번) 회귀·재현 시험."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import event_book
from app.core import db
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import compare_review, correction_jobs, reply_service
from app.modules.orchestration import entry, store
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


def _upload(client, *lines, rooms=(), replaces=None):
    return send(client, "\n".join(lines), seed.DIRECTOR, rooms, effective_from="2032-12-01", replaces_document_id=replaces)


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


def _move(client, doc, old_title, new_day, *, old_day=None, new_title=None, end_date=None, closed=False):
    cur = _row(client, old_title, old_day)
    before = dict(event_id=cur["event_id"], date=cur["date"], end_date=cur["end_date"], closed=cur["closed"])
    res = _confirm(client, doc, new_title or old_title, new_day, end_date=end_date, closed=closed, replaces=before)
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


def test_document_detail_and_annotate_after_remove_and_reconfirm(db_client, seeded_db):
    """[TEST] 1번: 정정 확인 뒤 일정 내리기를 해도 자료 상세가 500으로 깨지지 않고, 다시 올리면 취소 안내가 닫히며 annotate가 오염되지 않는다."""
    doc = _upload(db_client, "- 특별방학: 2033-01-07")
    assert _confirm(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-08", closed=True).status_code == 201
    _move(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-11", closed=True)
    star_item, = _corrections(db_client, seed.TEACHER)
    _confirm_review(db_client, star_item, seed.TEACHER)

    _remove(db_client, "특별방학")
    # 1a: 자료 상세 500(KeyError: 'location')이 나지 않아야 한다.
    opened = db_client.get(f"{BASE}/documents/{doc}", headers=headers(seed.DIRECTOR))
    assert opened.status_code == 200, opened.text
    assert opened.json()["document"]["conflicts"] == []

    # 취소 안내가 열려 있는 상태
    cancel_items = _corrections(db_client, seed.TEACHER)
    assert len(cancel_items) == 1 and "일정 취소(정상 운영)" in cancel_items[0]["request_preview"]

    # 1b: 원장이 일정을 다시 올리면 열려 있던 취소 안내가 닫혀야 한다.
    readded = _confirm(db_client, doc, "특별방학", "2033-01-07", end_date="2033-01-11", closed=True)
    assert readded.status_code == 201, readded.text
    assert _corrections(db_client, seed.TEACHER) == []

    # 1c: annotate()가 removed=true / 내부 정정 행으로 자료 조각을 state="바뀜"으로 오염시키지 않아야 한다.
    with seeded_db.connect() as conn:
        chunk_rows = [dict(r) for r in conn.execute(text(
            "SELECT id AS chunk_id, document_id, content FROM document_chunks WHERE document_id=:doc"
        ), dict(doc=doc)).mappings()]
        annotated = compare_review.annotate(conn, seed.ORG, chunk_rows, parent=True, rooms=[seed.CLASS_STAR])
    assert all("open_lines" not in r for r in annotated), annotated


def test_substring_title_live_event_stays_open_when_other_removed(db_client):
    """[TEST] 5번(부분 문자열): '소풍'을 내려도 같은 날 살아 있는 '숲 소풍'의 정정 안내는 닫히지 않는다."""
    doc = _upload(db_client, "- 소풍: 2033-01-05", "- 숲 소풍: 2033-01-08", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "소풍", "2033-01-05").status_code == 201
    assert _confirm(db_client, doc, "숲 소풍", "2033-01-08").status_code == 201
    _move(db_client, doc, "소풍", "2033-01-10")
    _move(db_client, doc, "숲 소풍", "2033-01-10")
    assert len(_corrections(db_client, seed.TEACHER)) == 2

    _remove(db_client, "소풍", date="2033-01-10")
    left = _corrections(db_client, seed.TEACHER)
    assert len(left) == 1
    assert "숲 소풍" in left[0]["request_preview"]


def test_date_chain_live_event_stays_open_when_other_removed(db_client):
    """[TEST] 5번(날짜 체인): A(12/14->12/15)를 내려도 같은 날을 거친 살아 있는 B(12/21->12/14)의 정정 안내는 닫히지 않는다."""
    doc = _upload(db_client, "- 생일잔치: 2032-12-14", "- 12월 생일잔치: 2032-12-21", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "생일잔치", "2032-12-14").status_code == 201
    assert _confirm(db_client, doc, "12월 생일잔치", "2032-12-21").status_code == 201
    # B를 먼저 12/14로 옮기고 A를 나중에 12/15로 옮기면, 옛 체인 방식(days |= dropped_days + strpos)에서는
    # A를 내릴 때 A의 dropped_days(12/14)가 살아 있는 B(chosen_days=12/14)까지 닫아 버렸다.
    _move(db_client, doc, "12월 생일잔치", "2032-12-14", old_day="2032-12-21")
    _move(db_client, doc, "생일잔치", "2032-12-15", old_day="2032-12-14")
    assert len(_corrections(db_client, seed.TEACHER)) == 2

    _remove(db_client, "생일잔치", date="2032-12-15")
    left = _corrections(db_client, seed.TEACHER)
    assert len(left) == 1
    assert "12월 생일잔치" in left[0]["request_preview"] and "14일" in left[0]["request_preview"]


def test_renamed_and_carried_event_closes_by_occasion(db_client):
    """[TEST] 5번(번호 기준): 제목을 바꾸거나 자료를 바꿔도(carry_events) 같은 일정 번호로 정정을 찾아 닫는다."""
    doc1 = _upload(db_client, "- 임시 휴원: 2033-01-05")
    assert _confirm(db_client, doc1, "임시 휴원", "2033-01-05", closed=True).status_code == 201
    _move(db_client, doc1, "임시 휴원", "2033-01-06", new_title="특별 휴원", closed=True)
    assert len(_corrections(db_client, seed.TEACHER)) == 1

    # 자료 바꾸기로 새 문서에 일정이 옮겨진 뒤 내려도 닫혀야 한다.
    doc2 = _upload(db_client, "- 특별 휴원: 2033-01-06\n추가 안내", replaces=doc1)
    assert doc2 != doc1
    _remove(db_client, "특별 휴원", date="2033-01-06")
    assert _corrections(db_client, seed.TEACHER) == []


def test_legacy_correction_without_occasion_is_not_closed(db_client, seeded_db):
    """[TEST] 5번(옛 기록): 일정 번호(occasion)가 없는 옛 정정 기록은 억지로 맞히지 않고 그대로 둔다."""
    doc = _upload(db_client, "- 가을 소풍: 2033-01-05", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "가을 소풍", "2033-01-05").status_code == 201
    _move(db_client, doc, "가을 소풍", "2033-01-10")
    items = _corrections(db_client, seed.TEACHER)
    assert len(items) == 1

    # 옛 기록처럼 conflicts[0]에서 occasion/event_id 번호를 지운다.
    with seeded_db.begin() as conn:
        conn.execute(text("""
            UPDATE event_checks
            SET conflicts = jsonb_set(conflicts, '{0}', (conflicts->0) - 'occasion' - 'event_id')
            WHERE org_id=:org AND classroom_id IS NULL
        """), dict(org=seed.ORG))

    _remove(db_client, "가을 소풍", date="2033-01-10")
    left = _corrections(db_client, seed.TEACHER)
    assert len(left) == 1 and "가을 소풍" in left[0]["request_preview"]


def test_twice_moved_event_uses_room_last_confirmed_date(db_client):
    """[TEST] 10번(2회 이동): 1차 정정(1/6)만 확인한 반에 2차(1/7)가 아닌 1월 6일로 취소 안내가 나간다."""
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
    assert "6일" in after[0]["request_preview"]
    assert "7일" not in after[0]["request_preview"]


def test_remove_while_worker_holds_lease_lets_worker_finish_cleanly(db_client, seeded_db):
    """[TEST] 10번(워커 선점 중 내리기): correction 워커가 선점한 상태에서 일정을 내려도 run()이 예외 없이 빈 결과로 종료한다."""
    doc = _upload(db_client, "- 별빛 눈놀이: 2033-01-05", rooms=[seed.CLASS_STAR])
    assert _confirm(db_client, doc, "별빛 눈놀이", "2033-01-05").status_code == 201
    _move(db_client, doc, "별빛 눈놀이", "2033-01-12")

    with seeded_db.begin() as conn:
        row = conn.execute(text("""
            SELECT * FROM agent_dispatch
            WHERE org_id=:org AND source_kind='event_check' AND work_type='correction' AND status='open'
        """), dict(org=seed.ORG)).mappings().one()
        claim = store.claim(conn, seed.ORG, row["id"], datetime.now(KST) + timedelta(minutes=5))
        assert claim is not None

    # 워커가 LLM 생성 중인 사이에 원장이 일정을 내린다.
    _remove(db_client, "별빛 눈놀이")

    # 워커가 complete를 호출할 때 ValueError("유효한 선점이 아니에요") 없이 정상 종료하고 검토는 남기지 않아야 한다.
    correction_jobs.run(dict(row), claim)
    assert _corrections(db_client, seed.TEACHER) == []
