"""[TEST] A 재시도의 검토 상태와 새 입력별 카드·알림을 복구한다."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.requests import commands
from tests.integration.db.test_a_reply import start, run
from tests.integration.db.test_fx_fail_replies import split
from tests.integration.db.test_fx_ntf_followup import set_active
from tests.integration.db.test_pr2fix_int import evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_r4fix_b import reported as reported
from tests.integration.db.test_request_lock_timeout import cards_of


def test_handoff_resume_reaches_review_without_public_card(seeded_db, monkeypatch):
    body = "[TEST] 내일 담임과 만나고 싶어요."
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)
    save = entry._Run.complete

    def interrupt(self, conn, org, claim, result):
        if result.item.work_type == "consultation":
            raise ConnectionError("[TEST] restart before save")
        return save(self, conn, org, claim, result)

    # 직접 execute하여 운영 오류 인계가 원래 열린 재시도 항목을 대신 닫지 않게 한다.
    from tests.integration.db.test_a_intake import dispatches
    with seeded_db.begin() as conn:
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None)
        claim = store.claim(conn, seed.ORG, root["id"], datetime.now(KST) + entry.INTERVAL)
        event = entry._incident(conn, root)
        _, dialogue = entry._request(conn, event)
    model = split(body, handoff=dict(needed="consultation", quote=body))
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR="test", OPENAI_API_KEY="test"), \
            patch.object(entry, "OpenAIModel", return_value=model), patch.object(entry._Run, "complete", interrupt):
        instance = entry._Run(event, claim, dialogue, {})
        with pytest.raises(ExceptionGroup):
            instance.execute(root)
    with seeded_db.begin() as conn:
        item = next(r for r in dispatches(conn, rid) if r["work_type"] == "consultation")
        conn.execute(text("UPDATE agent_dispatch SET lease_until=NULL WHERE id=:id"), dict(id=item["id"]))
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "classified"
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        entry.run_dispatch(item["id"])
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
        review, = conn.execute(text("SELECT card_id,status FROM agent_reviews WHERE dispatch_id=:id"),
                               dict(id=item["id"])).all()
        assert review.card_id is None and review.status == "pending"
    assert not cards_of(seeded_db, rid)


def test_same_scope_kind_on_new_input_keeps_confirmation(seeded_db):
    body = "[TEST] 옆 반 선생님과 상담하고 싶어요."
    classifier = SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="other_teacher"))
    with seeded_db.begin() as conn:
        rid = start(conn, kind="consultation", body=body)
    run(seeded_db, rid, classifier)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, body)
    run(seeded_db, rid, classifier)
    active = [c for c in cards_of(seeded_db, rid) if c["kind"] == "consult_slots" and c["status"] == "pending"]
    assert len(active) == 1
    with seeded_db.connect() as conn:
        notices = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND detail ? 'scope_notice_kind'"), dict(id=rid))
        latest = entry.latest_parent_version(commands.messages(conn, seed.ORG, rid))
        assert notices == 1
        assert conn.scalar(text("SELECT input_version FROM agent_reviews WHERE card_id=:id"), dict(id=active[0]["id"])) == latest


def test_report_restores_followup_during_review(seeded_db, reported):
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, reported, seed.PARENT, "[TEST] 식단?")
    run(seeded_db, reported)
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, reported, seed.PARENT, "[TEST] 원비 결제해 주세요?")
    run(seeded_db, reported, SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="payment")))
    previous = list(parent_notices(seeded_db, reported))
    set_active(seeded_db, seed.DIRECTOR, True)
    entry.sweep(datetime.now(KST), "api")
    active = [c for c in cards_of(seeded_db, reported) if c["kind"] == "director_report" and c["status"] == "pending"]
    assert len(active) == 1
    assert parent_notices(seeded_db, reported) == previous + [(seed.DIRECTOR, active[0]["id"])]


def test_coalesced_followup_is_not_selected_again(seeded_db, reported):
    from app.modules.notifications.notifications import missing_followups
    set_active(seeded_db, seed.TEACHER, False)
    set_active(seeded_db, seed.DIRECTOR, False)
    rid = reported
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 식단?")
        req = commands.get_request(conn, seed.ORG, rid)
        entry.set_status(conn, req, "classified", action="classified")
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 준비물?")
    entry.run_source("request", rid)
    set_active(seeded_db, seed.DIRECTOR, True)
    entry.sweep(datetime.now(KST), "api")
    assert len(parent_notices(seeded_db, rid)) == 1
    with seeded_db.connect() as conn:
        assert not [r for r in missing_followups(conn) if r.org_id == seed.ORG]
