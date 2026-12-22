"""[TEST] 교직원 글은 보호자 요청·발송 카드와 분리해 검토함까지 보낸다."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.graphs import answer
from app.core import config
from app.mock import seed
from tests.integration.api.test_staff_ask import Model, add_doc
from tests.integration.db.test_cards import BASE, auth

URL = BASE + "/staff/instructions"


@pytest.fixture
def inquiry(db_client, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(answer, "OpenAIModel", Model)
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    Model.calls = []
    return dict(classroom_id=str(seed.CLASS_STAR), body="[TEST] 수건 준비물 010-1111-2222",
                work_type="inquiry", client_request_id=str(uuid4()))


def counts(engine):
    with engine.connect() as conn:
        return tuple(conn.scalar(text(f"SELECT count(*) FROM {t}"))
                     for t in ("requests", "request_messages", "cards", "approvals", "notifications"))


def test_inquiry_review_and_replay(inquiry, seeded_db, db_client):
    teacher = auth(seed.TEACHER)
    add_doc("db", "준비물은 수건이에요.", target=seed.CLASS_STAR)
    add_doc("db", "수건 준비물 다른 반 전용", target=seed.CLASS_SUN)
    before = counts(seeded_db)
    response = db_client.post(URL, headers=teacher, json=inquiry)
    assert response.status_code == 200, response.text
    source = response.json()["source_id"]
    assert db_client.post(URL, headers=teacher, json=inquiry).json() == response.json()
    assert counts(seeded_db) == before
    assert len(Model.calls) == 2 and "010-1111-2222" not in str(Model.calls) and "다른 반 전용" not in str(Model.calls)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""
            SELECT seq,work_type,role,status FROM agent_dispatch WHERE source_id=:key ORDER BY seq NULLS FIRST
        """), dict(key=source)).all()
        assert rows == [(None, None, None, "done"), (1, "inquiry", "reply", "done")]
        review = conn.execute(text("SELECT * FROM agent_reviews WHERE incident_id=:key"), dict(key=source)).one()
        assert review.assignee_id == seed.TEACHER and review.payload["evidence_ids"] and not review.card_id
    def visible(actor):
        items = db_client.get(BASE + "/staff/reviews", headers=auth(actor)).json()["items"]
        return [r for r in items if r["target"]["source_id"] == source]
    item, = visible(seed.TEACHER)
    assert item["kind"] == "reply_draft" and item["reason"] == "준비물은 수건이에요."
    assert not visible(seed.TEACHER_OTHER)
    assert db_client.post(f"{BASE}/staff/reviews/{item['id']}/decisions", headers=teacher,
                          json=dict(version=item["version"], action="confirm")).status_code == 200
    assert not visible(seed.TEACHER) and counts(seeded_db) == before


def test_scope_consent_and_legacy(inquiry, db_client, seeded_db, monkeypatch):
    def send(actor, **changes):
        return db_client.post(URL, headers=auth(actor), json=inquiry | changes)
    assert send(seed.PARENT).status_code == 403
    assert send(seed.TEACHER_OTHER).status_code == 404
    assert send(seed.DIRECTOR, child_id=str(seed.CHILD_OTHER)).status_code == 404
    assert send(seed.TEACHER, body="  ").status_code == 422
    assert send(seed.TEACHER, guardian_id=str(seed.PARENT)).status_code == 422
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM user_consents WHERE user_id=:id"), dict(id=seed.TEACHER))
    assert send(seed.TEACHER).json()["error"]["code"] == "CONSENT_REQUIRED"
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert send(seed.DIRECTOR).status_code == 404
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))
    assert not Model.calls


def test_no_evidence_and_risk(inquiry, db_client, seeded_db):
    for body, code in [("[TEST] 없는 자료를 알려 주세요", "H3"), ("[TEST] 다른 아이의 연락처", "H7")]:
        response = db_client.post(URL, headers=auth(seed.TEACHER),
                                  json=inquiry | dict(body=body, client_request_id=str(uuid4())))
        with seeded_db.connect() as conn:
            assert conn.scalar(text("""
                SELECT h.code FROM agent_holds h JOIN agent_reviews r USING (dispatch_id)
                WHERE r.incident_id=:id
            """), dict(id=response.json()["source_id"])) == code
