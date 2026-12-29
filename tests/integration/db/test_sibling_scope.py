"""[TEST] 가족 관계는 이름을 숨긴 채 전달하고 개인 기록은 접수한 아이 범위를 지켜요."""
import json

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.documents import reply_service
from tests.integration.db.test_a_reply import run_all, start


@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("private", [False, True])
def test_sibling_identity_and_records(seeded_db, monkeypatch, linked, private):
    seen, drafted = [], []
    if linked:
        with seeded_db.begin() as conn:
            conn.execute(text("INSERT INTO child_guardians (org_id,child_id,user_id,relation) VALUES (:o,:c,:u,'mother')"),
                         dict(o=seed.ORG, c=seed.CHILD_OTHER, u=seed.PARENT))
    body = "[TEST] 바다의 낮잠 기록이 궁금해요." if private else "[TEST] 바다도 입학 상담을 부탁드려요."

    class Model:
        def json(self, system, user):
            data = json.loads(user)
            if "request_type" not in data:
                return {}
            seen.append((system, data))
            fields = dict(topic_key="other", risk_level="normal", urgency="normal", intent="ask",
                          child_info="other" if private else None, out_of_scope_kind="other_family" if private else None)
            return dict(fields, items=[dict(fields, work_type="inquiry" if private else "consultation", quote=data["body"],
                boundary=dict(scope_kind="other_family" if private else None, subject_child_id=None, independent=True))])

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: Model())
    monkeypatch.setattr(reply_service, "draft_answer", lambda *a, **kw: drafted.append(a))
    with seeded_db.begin() as conn:
        rid = start(conn, "inquiry", body)
    run_all(seeded_db, rid, Model())
    assert seen and drafted == []
    system, data = seen[0]
    assert "바다" not in str(data) and "보호자의 다른 자녀" in system
    assert ("보호자의 다른 자녀" in data["body"]) is linked
    assert data["verified_target"]["child_id"] == str(seed.CHILD)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""SELECT d.work_type,e.detail->'flags' AS flags FROM agent_dispatch d JOIN events e
            ON e.detail->>'dispatch_id'=d.id::text AND e.action='assigned' AND e.detail ? 'flags'
            WHERE d.incident_id=:r AND d.seq IS NOT NULL"""),
                            dict(r=rid)).all()
    assert any(row.work_type == ("inquiry" if private else "consultation") for row in rows)
    assert any(row.flags.get("out_of_scope_kind") == "other_family" for row in rows) is private
