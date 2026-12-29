"""[TEST] 검토함에서 후속 요청을 만들면 주기 점검을 기다리지 않고 커밋 뒤 바로 배정 작업을 넣는다."""

from uuid import UUID

from sqlalchemy import text

from app.core import jobs, users
from app.core.auth import issue_token
from app.mock import seed
from app.modules.consultations import slots
from app.modules.requests import commands
from tests import fake_supervisor
from tests.integration.db.test_a_reply import model, run
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_fx_fail_replies import request, split


def test_create_followup_dispatches_new_request_after_commit(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)
    body = f"[TEST] 집에서의 놀이 이야기로 {future_day()}에 담임과 따로 만나고 싶어요."
    rid = request(seeded_db, body)
    model(monkeypatch, lambda data: dict(text="", no_evidence=True, evidence=[]))
    run(seeded_db, rid, split(body, handoff=dict(needed="consultation", quote=body)))
    with seeded_db.connect() as conn:
        review = conn.execute(text("""
            SELECT r.id,r.version FROM agent_dispatch d JOIN agent_reviews r ON d.id=r.dispatch_id
            WHERE d.incident_id=:id AND d.work_type='consultation'
        """), dict(id=rid)).one()

    queued = []

    def dispatch(job, object_id, background_tasks):
        # 작업을 넣는 시점에는 후속 요청과 배정 행이 이미 커밋돼 있어야 한다.
        with seeded_db.connect() as conn:
            committed = commands.get_request(conn, ORG, object_id)["type"], conn.scalar(text("""
                SELECT count(*) FROM agent_dispatch WHERE source_kind='request' AND source_id=:id
            """), dict(id=str(object_id)))
        queued.append((job, str(object_id), committed))

    monkeypatch.setattr(jobs, "dispatch", dispatch)
    headers = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    url = f"/api/v1/staff/reviews/{review.id}/decisions"
    decision = dict(action="create_followup", version=review.version)
    first = db_client.post(url, headers=headers, json=decision)
    assert first.status_code == 200, first.text
    linked = UUID(first.json()["followup_request_id"])
    assert queued == [("request", str(linked), ("consultation", 1))]
    # 같은 결정을 다시 보내면 같은 후속 요청을 돌려주고 작업은 다시 넣지 않는다.
    again = db_client.post(url, headers=headers, json=decision)
    assert again.status_code == 200, again.text
    assert UUID(again.json()["followup_request_id"]) == linked
    assert len(queued) == 1
