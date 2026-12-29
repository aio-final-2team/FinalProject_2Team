"""[TEST] 옛 날짜 점검의 물음·범위·재시도 보장은 자료 맞춰 보기가 이어받는다."""
import pytest
from sqlalchemy import text
from agents import doc_compare
from app.core import jobs
from app.mock import seed
from app.modules.documents import compare_jobs
from app.modules.orchestration import entry
from tests.integration.db.test_doc_compare import upload, show, alerts
from tests.integration.db.test_doc_compare import reader as reader
from tests.integration.db.test_pr2fix_int import design_a as design_a


@pytest.mark.parametrize("day", ["24", "31"])
@pytest.mark.parametrize("section", [False, True])
def test_disagreement_keeps_both_values_and_notifies_once(db_client, seeded_db, reader, day, section):
    def body(day):
        return f"## 별빛체험\n별빛체험은 12월 {day}일이에요." if section else f"별빛체험은 12월 {day}일이에요."
    upload(db_client, body("25"), seed.TEACHER, [seed.CLASS_STAR])
    new = upload(db_client, body(day), seed.TEACHER, [seed.CLASS_STAR])
    check, = show(db_client, new)["conflicts"]
    assert {f["value"] for f in check["lines"]} == {"12월 25일", f"12월 {day}일"}
    assert alerts(seeded_db) == [seed.TEACHER]
    entry.run_dispatch(compare_jobs.pending(seed.ORG, new))
    assert alerts(seeded_db) == [seed.TEACHER]
    assert len(show(db_client, new)["conflicts"]) == 1
    assert upload(db_client, body(day), seed.TEACHER, [seed.CLASS_STAR]) == new


def test_other_room_and_matching_date_do_not_notify(db_client, seeded_db, reader):
    upload(db_client, "별빛체험은 12월 25일이에요.", rooms=[seed.CLASS_SUN])
    new = upload(db_client, "별빛체험은 12월 24일이에요.", rooms=[seed.CLASS_STAR])
    assert not show(db_client, new)["conflicts"]
    upload(db_client, "별빛체험은 12월 24일이에요.\n물병을 챙겨요.", rooms=[seed.CLASS_STAR])
    assert not alerts(seeded_db)


def test_notification_and_question_rollback_together(db_client, seeded_db, reader, monkeypatch):
    upload(db_client, "별빛체험은 12월 25일이에요.", rooms=[seed.CLASS_STAR])
    monkeypatch.setattr(jobs, "dispatch", lambda *args: None)
    new = upload(db_client, "별빛체험은 12월 24일이에요.", rooms=[seed.CLASS_STAR])
    save = compare_jobs.save
    def fail(*args):
        save(*args)
        raise RuntimeError("[TEST] 저장 실패")
    monkeypatch.setattr(compare_jobs, "save", fail)
    from app.modules.documents import event_jobs
    entry.run_dispatch(event_jobs.pending(seed.ORG, new))
    assert not alerts(seeded_db) and not show(db_client, new)["conflicts"]
    monkeypatch.setattr(compare_jobs, "save", save)
    from tests.integration.db.test_doc_compare import BASE, headers
    assert db_client.post(f"{BASE}/documents/{new}/comparison", headers=headers(seed.DIRECTOR)).status_code == 202
    entry.run_dispatch(compare_jobs.pending(seed.ORG, new))
    assert alerts(seeded_db) == [seed.TEACHER] and len(show(db_client, new)["conflicts"]) == 1
