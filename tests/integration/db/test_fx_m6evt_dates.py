"""[TEST] 통신문 날짜 불일치는 대기 문서를 포함해 담임에게 확인한다."""
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core import config, users
from app.mock import seed
from app.modules.documents import calendar, ingest, ports
from app.modules.orchestration import entry
from tests.integration.db.test_a_sources import ROOM, STAFF, TODAY, upload
from tests.integration.db.test_fx_m6evt_events import rows
from tests.integration.db.test_pr2fix_int import design_a as design_a


def alerts(db, doc):
    with db.connect() as conn:
        return conn.execute(text("""
            SELECT n.recipient_id,n.kind,n.body FROM notifications n
            WHERE EXISTS (SELECT FROM agent_dispatch d WHERE d.source_kind='event_check' AND d.source_id=:doc
                          AND n.dedupe_key LIKE 'event_check:' || d.incident_id || ':%')
            ORDER BY n.id
        """), dict(doc=str(doc["id"]))).all()


@pytest.mark.parametrize("new_day", ["2026-12-24", "2027-01-25"])
def test_pending_notice_requests_teacher_confirmation(seeded_db, monkeypatch, new_day):
    schedule, _ = upload("- 별빛체험: 2026-12-25", kind="schedule")
    before = calendar.listing(users.get_user(seed.TEACHER), TODAY, TODAY + timedelta(days=90))
    notice, _ = upload(f"- 별빛체험: {new_day}")
    assert notice["status"] == "conflict_pending" and ingest.view(notice)["conflicts"]
    # 실행 설정을 바꿔도 A로 시작한 사건의 확인은 계속된다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert entry.run_source("event_check", notice["id"])
    checks = [r for r in rows(seeded_db, notice) if r.work_type == "event_check"]
    assert len(checks) == 1, "[TEST] 확인 대기 문서에도 행사 담당이 필요해요"
    check, = checks
    assert check.code == "H1" and check.status == "held" and check.review_id
    assert {f["date"] for f in check.facts} == {"2026-12-25", new_day}
    alert, = alerts(seeded_db, notice)
    assert (alert.recipient_id, alert.kind) == (seed.TEACHER, "needs_info")
    assert "별빛체험" in alert.body and "확인" in alert.body
    assert all(day in alert.body for day in ("2026-12-25", new_day))
    assert entry.run_source("event_check", notice["id"])
    assert alerts(seeded_db, notice) == [alert]
    again, created = upload(f"- 별빛체험: {new_day}")
    assert not created and again["id"] == notice["id"]
    assert calendar.listing(users.get_user(seed.TEACHER), TODAY, TODAY + timedelta(days=90)) == before
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM documents WHERE id=:id"), dict(id=schedule["id"])) == "active"
        assert notice["id"] not in {r["document_id"] for r in ports.calendar(conn, seed.ORG, STAFF, "event_check", "별빛체험")}


@pytest.mark.parametrize("sections", [False, True])
def test_second_and_third_mismatch_each_notify_teacher(seeded_db, sections):
    names = ("별빛체험", "하늘체험", "바다체험")

    def body(days):
        return "\n".join(f"## {name}\n{day}" if sections else f"- {name}: {day}"
                         for name, day in zip(names, days, strict=True))

    upload(body(("2026-12-23", "2026-12-24", "2026-12-25")), kind="schedule")
    notice, _ = upload(body(("2026-12-23", "2026-12-25", "2026-12-28")))
    assert notice["status"] == ("active" if sections else "conflict_pending")
    assert entry.run_source("event_check", notice["id"])
    checks = {r.event_key: r for r in rows(seeded_db, notice) if r.work_type == "event_check"}
    assert set(checks) == set(names)
    assert checks[names[0]].code is None
    assert all(checks[name].code == "H1" for name in names[1:])
    notices = alerts(seeded_db, notice)
    assert len(notices) == 2
    assert all(n.recipient_id == seed.TEACHER and n.kind == "needs_info" for n in notices)
    assert all(sum(name in n.body for n in notices) == 1 for name in names[1:])
    assert all(names[0] not in n.body for n in notices)


def test_matching_dates_and_other_room_do_not_notify(seeded_db):
    upload("- 겨울놀이: 2026-12-25", (seed.CLASS_SUN,), kind="schedule")
    upload("- 별빛체험: 2026-12-23", kind="schedule")
    notice, _ = upload("- 별빛체험: 2026-12-23\n- 겨울놀이: 2026-12-24")
    assert entry.run_source("event_check", notice["id"])
    assert not alerts(seeded_db, notice)
    assert all(r.code is None for r in rows(seeded_db, notice))


def test_distant_dates_in_sections_also_request_confirmation(seeded_db):
    upload("## 별빛체험\n2026-12-25", kind="schedule")
    notice, _ = upload("## 별빛체험\n2027-01-25")
    assert entry.run_source("event_check", notice["id"])
    check, = [r for r in rows(seeded_db, notice) if r.work_type == "event_check"]
    assert check.code == "H1"
    assert {f["date"] for f in check.facts} == {"2026-12-25", "2027-01-25"}
    assert len(alerts(seeded_db, notice)) == 1


def test_later_pending_notice_reports_its_own_dates(seeded_db):
    upload("- 별빛체험: 2026-12-25", kind="schedule")
    first, _ = upload("- 별빛체험: 2026-12-24")
    assert entry.run_source("event_check", first["id"])
    later, _ = upload("- 별빛체험: 2026-12-28")
    assert entry.run_source("event_check", later["id"])
    alert, = alerts(seeded_db, later)
    assert "2026-12-28" in alert.body and "2026-12-25" in alert.body
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM event_checks WHERE has_conflict AND resolved_at IS NULL")) == 1
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'")) == 1


def test_pending_notification_rolls_back_with_review_and_retries(seeded_db, monkeypatch):
    upload("- 별빛체험: 2026-12-25", kind="schedule")
    notice, _ = upload("- 별빛체험: 2026-12-24")
    save = entry.cards.save_review

    def fail(*args, **kwargs):
        raise RuntimeError("[TEST] 검토 저장 실패")

    monkeypatch.setattr(entry.cards, "save_review", fail)
    with pytest.raises(RuntimeError, match="검토 저장 실패"):
        entry.run_source("event_check", notice["id"])
    assert not rows(seeded_db, notice) and not alerts(seeded_db, notice)
    monkeypatch.setattr(entry.cards, "save_review", save)
    assert entry.run_source("event_check", notice["id"])
    assert len(alerts(seeded_db, notice)) == 1


def test_legacy_pending_response_and_history_remain_unchanged(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    old, _ = upload("- 별빛체험: 2026-12-25", kind="schedule")
    notice, created = upload("- 별빛체험: 2026-12-24")
    assert created and notice["status"] == "conflict_pending"
    expected = dict(id=notice["id"], title="[TEST] 안내.txt", display_title="[TEST] 안내", doc_type="notice", visibility="all",
                    classroom_ids=[ROOM], effective_from=TODAY, effective_to=None, status="conflict_pending",
                    ingest_status="succeeded", supersedes_id=None, chunk_count=1, error=None,
                    conflicts=[dict(label="별빛체험", kind="date", value="2026-12-24", location="본문",
                                    other_document_id=str(old["id"]), other_document_title="[TEST] 안내.txt",
                                    other_location="본문", other_value="2026-12-25")])
    assert ingest.view(notice) == expected
    with seeded_db.connect() as conn:
        history = conn.execute(text("SELECT action,detail FROM events WHERE detail->>'document_id'=:id"),
                               dict(id=str(notice["id"]))).all()
        assert history == [("checked", dict(document_id=str(notice["id"]), chunk_count=1,
                                            conflicts=expected["conflicts"], suspicious_chunk_indexes=[]))]
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_id=:id AND work_type<>'menu_read'"),
                               dict(id=str(notice["id"])))
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    assert upload("- 별빛체험: 2026-12-24")[1] is False
    assert not entry.run_source("event_check", notice["id"])
    assert not alerts(seeded_db, notice) and ingest.view(notice) == expected
