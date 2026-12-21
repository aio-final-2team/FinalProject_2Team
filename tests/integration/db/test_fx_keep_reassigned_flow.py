"""[TEST] 실제 A 실행 뒤 재배정 담당·새 카드·후속 알림·미배정 연결을 함께 확인한다."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import ports
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence


@pytest.mark.parametrize("case", ["inquiry", "manual", "consultation", "inactive", "unassigned"])
def test_actual_followup_preserves_director_assignment(db_client, seeded_db, monkeypatch, evidence, case):
    switch(monkeypatch, "a")
    kind = "consultation" if case in ("manual", "consultation") else "inquiry"
    rid, (old,), _ = prepare(seeded_db, kind=kind, question=kind == "consultation")
    changed = db_client.post(f"{BASE}/cards/{old}/reassign", headers=auth(seed.DIRECTOR),
                             json=dict(assignee_id=str(seed.TEACHER_OTHER), reason="[TEST] 원장 인계"))
    assert changed.status_code == 200, changed.text
    expected = seed.TEACHER_OTHER
    with seeded_db.begin() as conn:
        if case in ("inactive", "unassigned"):
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER_OTHER))
            expected = seed.TEACHER
        if case == "unassigned":
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER))
            expected = None
    body = ("[TEST] 다른 선생님과 상담하고 싶어요." if case == "manual" else
            f"[TEST] {future_day()} 담임 상담을 희망해요." if kind == "consultation" else QUESTION)
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json=dict(body=body))
    assert response.status_code == 201, response.text
    version = response.json()["message"]["id"]
    with seeded_db.connect() as conn:
        root = conn.execute(text("SELECT teacher_id FROM agent_dispatch WHERE incident_id=:rid AND input_version=:v AND seq IS NULL"),
                            dict(rid=rid, v=version)).scalar_one()
        assert root == expected
    model = SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="other_teacher")) if case == "manual" else None
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    run(seeded_db, rid, model)
    if case == "unassigned":
        # 미배정 카드는 기존 후속 복구로 원장에게 연결되며 같은 알림을 다시 만들지 않는다.
        for _ in range(2):
            entry.sweep(datetime.now(KST), "api")
    with seeded_db.connect() as conn:
        assert ports.get_request(conn, seed.ORG, rid)["assignee_id"] == expected
        card, = conn.execute(text("""
            SELECT c.* FROM cards c JOIN agent_reviews r ON r.card_id=c.id
            WHERE c.request_id=:rid AND r.input_version=:v AND c.kind<>'director_report'
        """), dict(rid=rid, v=version)).mappings().all()
        assert card["assignee_id"] == expected
        assert card["kind"] == ("consult_slots" if kind == "consultation" else "reply_draft")
        assert card["status"] == ("pending" if expected else "unassigned")
        assert conn.scalar(text("SELECT status FROM cards WHERE id=:id"), dict(id=old)) == "rejected"
        if case == "consultation":
            teachers = conn.scalars(text("SELECT teacher_id FROM consultation_slots WHERE card_id=:id"),
                                    dict(id=card["id"])).all()
            assert teachers and set(teachers) == {expected}
        notices = conn.execute(text("SELECT recipient_id,card_id FROM notifications WHERE request_id=:rid AND kind='parent_message'"),
                               dict(rid=rid)).all()
        assert {who for who, _ in notices} == {expected or seed.DIRECTOR}
        if case == "unassigned":
            assert notices == [(seed.DIRECTOR, card["id"])]
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='user'"),
                           dict(rid=rid)) == 2
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=:id"), dict(id=card["id"]))
