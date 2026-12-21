"""[TEST] 새 글도 처음 접수의 감독 AI 판단과 원장 보고 경로를 지난다."""

from db.seeds.pii import seed_text


import json
from uuid import uuid4

import pytest

from app.core.request_rules import classify
from app.mock import seed
from app.modules.requests import redraft, supervisor
from tests.integration.db.test_cards import BASE, auth, create
from tests.integration.db.test_request_tools_db import sent_inquiry
from tests.integration.db.test_requests import rows


@pytest.mark.parametrize("body, model_risk", [
    ("[TEST] 아이가 다쳤어요. 처리해 주세요.", "normal"),
    ("[TEST] 귀가한 아이 몸 상태를 보니 바로 확인이 필요해요.", "urgent"),
    ("[TEST] 교실에서 있었던 일을 아이가 무서워하며 이야기해요.", "urgent"),
])
def test_followup_uses_intake_supervisor_and_reports_once(db_client, seeded_db, monkeypatch, body, model_risk):
    card, _ = sent_inquiry(db_client, seeded_db, monkeypatch)
    seen = []

    class Supervisor:
        def json(self, system, user):
            assert seeded_db.pool.checkedout() == 0
            seen.append(json.loads(user)["body"])
            return {"risk_level": model_risk, "risk_category": "child_safety", "topic_key": "safety"}

    if model_risk == "urgent":
        assert classify("inquiry", body)["risk_level"] == "normal"  # 낱말 대역으로는 전환 안 되는 표현
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: Supervisor())
    monkeypatch.setenv("ANSWER_WRITER", "stub")  # 답변 AI가 꺼져도 감독 판단은 한다
    response = db_client.post(f"{BASE}/requests/{card['request_id']}/messages", headers=auth(seed.PARENT),
                              json={"body": body})
    assert response.status_code == 201, response.text
    assert seen == [f"보호자: 겨울방학 언제부터인가요?\n선생님: [TEST] 지난번 회신\n보호자: {body}"]
    req = rows(seeded_db, "requests", card["request_id"])[0]
    assert (req["risk_level"], req["status"]) == ("urgent", "escalated")
    cards = rows(seeded_db, "cards", card["request_id"])
    reply = next(c for c in cards if c["kind"] == "reply_draft")
    assert not reply["draft"].get("text") and reply["check_result"] is None
    reports = [c for c in cards if c["kind"] == "director_report"]
    assert len(reports) == 1 and reports[0]["draft"]["summary"] == seen[0][:60]
    notices = rows(seeded_db, "notifications", card["request_id"])
    assert sum(n["recipient_id"] == seed.DIRECTOR and n["kind"] == "urgent_complaint" for n in notices) == 1
    # 이미 긴급인 대화의 추가 글과 일꾼 재전달로 보고·긴급 알림이 늘지 않는다.
    assert db_client.post(f"{BASE}/requests/{card['request_id']}/messages", headers=auth(seed.PARENT),
                          json={"body": "[TEST] 추가로 확인 부탁해요."}).status_code == 201
    redraft.redraft_request(card["request_id"])
    assert len([c for c in rows(seeded_db, "cards", card["request_id"]) if c["kind"] == "director_report"]) == 1
    assert sum(n["kind"] == "urgent_complaint" for n in rows(seeded_db, "notifications", card["request_id"])) == 2


@pytest.mark.parametrize("kind", ["medication", "pickup"])
def test_care_messages_keep_their_existing_path(db_client, seeded_db, monkeypatch, kind):
    def unexpected(*args, **kwargs):
        pytest.fail("[TEST] 투약·귀가 글은 감독 분류 대상이 아니에요")

    monkeypatch.setattr(supervisor, "classify_request", unexpected)
    response = db_client.post(f"{BASE}/requests", headers=auth(seed.PARENT), json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": kind, "body": "[TEST] 돌봄 요청"})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                          json={"body": "[TEST] 추가 글"}).status_code == 201
    assert rows(seeded_db, "cards", rid) == []
    assert rows(seeded_db, "requests", rid)[0]["risk_level"] is None


def test_answered_complaint_followup_uses_the_same_safety_path(db_client, seeded_db):
    response = db_client.post(f"{BASE}/requests", headers=auth(seed.PARENT), json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "complaint", "body": "[TEST] 안내가 부족해요"})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    card = next(c for c in rows(seeded_db, "cards", rid) if c["kind"] == "reply_draft")
    assert db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json={
        "version": card["version"], "decision": "edit_approve", "edited_content": {"text": "[TEST] 확인했어요"}}).status_code == 200
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                          json={"body": "[TEST] 아이가 다쳤어요."}).status_code == 201
    assert rows(seeded_db, "requests", rid)[0]["risk_level"] == "urgent"
    assert len([c for c in rows(seeded_db, "cards", rid) if c["kind"] == "director_report"]) == 1


def test_followup_after_director_instruction_creates_actionable_report(db_client, seeded_db):
    rid, reply_id = create(db_client, "inquiry")
    response = db_client.post(f"{BASE}/cards/{reply_id}/decisions", headers=auth(seed.TEACHER),
                              json={"version": 1, "decision": "escalate"})
    assert response.status_code == 200, response.text
    old_report_id = response.json()["next_card_id"]
    response = db_client.post(f"{BASE}/cards/{old_report_id}/instructions", headers=auth(seed.DIRECTOR),
                              json={"version": 1, "instruction": "[TEST] 확인한 내용을 보호자에게 안내해 주세요."})
    assert response.status_code == 200, response.text
    old_report = rows(seeded_db, "cards", rid)
    old_report = next(c for c in old_report if str(c["id"]) == old_report_id)
    assert old_report["status"] == "done" and old_report["closed_at"] is not None
    reply = next(c for c in rows(seeded_db, "cards", rid) if str(c["id"]) == reply_id)
    response = db_client.post(f"{BASE}/cards/{reply_id}/decisions", headers=auth(seed.TEACHER), json={
        "version": reply["version"], "decision": "edit_approve", "edited_content": {"text": "[TEST] 확인해서 안내했어요."}})
    assert response.status_code == 200, response.text
    assert rows(seeded_db, "requests", rid)[0]["status"] == "sent_or_booked"
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                              json={"body": "[TEST] 오늘 아이가 다쳤어요. 바로 확인해 주세요."})
    assert response.status_code == 201, response.text
    assert rows(seeded_db, "requests", rid)[0]["status"] == "escalated"
    reports = [c for c in rows(seeded_db, "cards", rid) if c["kind"] == "director_report"]
    assert len(reports) == 2
    assert next(c for c in reports if c["id"] == old_report["id"]) == old_report
    new_report = next(c for c in reports if c["id"] != old_report["id"])
    assert new_report["status"] == "pending" and new_report["assignee_id"] == seed.DIRECTOR
    response = db_client.get(f"{BASE}/cards?filter=needs_review&kind=director_report&size=100",
                             headers=auth(seed.DIRECTOR))
    assert response.status_code == 200, response.text
    assert str(new_report["id"]) in [c["id"] for c in response.json()["items"]]
    response = db_client.post(f"{BASE}/cards/{new_report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json={"version": new_report["version"], "instruction": "[TEST] 새 상황을 확인해 주세요."})
    assert response.status_code == 200, response.text


def test_a_followup_reclassifies_whole_dialogue_and_replaces_evidence(seeded_db, monkeypatch):

    from app.modules.requests import commands
    from tests.integration.db.test_a_reply import EVENT, ORG, QUESTION, QUOTE, model, run, start, upload

    upload(f"{EVENT} {QUOTE}")
    with seeded_db.begin() as conn:
        rid = start(conn)
    model(monkeypatch, lambda data: dict(text="[TEST] 물통", evidence=[
        dict(chunk_id=next(c["chunk_id"] for c in data["chunks"] if QUOTE in c["content"]), quote=QUOTE)]))
    initial, = run(seeded_db, rid)
    assert initial.cards[0].payload["check_result"]["passed"]
    previous, extra = "[TEST] 담임 답변", "[TEST] 다른 준비물도 있나요?"
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, rid, lock=True)
        commands.set_status(conn, req, "approved", action="approved", actor_type="user", actor_id=seed.TEACHER)
        commands.append_message(conn, ORG, rid, seed.TEACHER, previous)
        commands.set_status(conn, req, "sent_or_booked", action="sent", actor_type="user", actor_id=seed.TEACHER)
        mid = commands.append_message(conn, ORG, rid, seed.PARENT, extra)

    seen = []

    class Planner:
        def json(self, system, user):
            seen.append(json.loads(user)["body"])
            return {"intent": "ask"}

    model(monkeypatch, lambda data: dict(text="", evidence=[], no_evidence=True))
    redraft.redraft_request(rid)  # legacy 재전달은 이미 A로 시작한 요청을 처리하지 않는다.
    result, = run(seeded_db, rid, Planner())
    assert seen == ["\n".join([QUESTION, previous, extra])]
    assert result.cards[0].payload["previous_text"] == previous
    with seeded_db.connect() as conn:
        row = conn.execute(seed_text(conn, """
            SELECT c.draft,c.check_result FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE r.incident_id=:rid AND r.input_version=:mid AND c.request_id=:rid
              AND NOT EXISTS (SELECT FROM card_evidence e WHERE e.card_id=c.id)
        """, reads=('cards.draft', 'cards.check_result')), dict(rid=rid, mid=mid)).one()
        assert row.draft["previous_text"] == previous and row.draft["text"] == ""
        assert not row.check_result["passed"] and commands.get_request(conn, ORG, rid)["body"] == QUESTION
        assert len(commands.messages(conn, ORG, rid)) == 3
