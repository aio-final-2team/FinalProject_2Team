"""[TEST] 담임 확인 카드는 현재 담임에게 가고 원장 지시의 수동 회신을 막지 않는다."""

from types import SimpleNamespace

import anyio
import pytest
from sqlalchemy import text

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import ports
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_request_lock_timeout import cards_of, queued

BODY = "[TEST] 옆 반 선생님과 상담하고 싶어요."


@pytest.mark.parametrize("replacement", [seed.TEACHER_OTHER, None], ids=["new_teacher", "unassigned"])
def test_confirmation_uses_current_homeroom_after_model(db_client, seeded_db, monkeypatch, replacement):
    switch(monkeypatch, "a")
    rid, tasks = queued(BODY, "consultation")
    calls = []

    def classify(*_):
        with seeded_db.begin() as conn:
            # 모델 호출 동안 접수 잠금이 없고, 저장 전에 배치 변경이 실제로 커밋된다.
            conn.execute(text("SELECT id FROM requests WHERE id=:id FOR UPDATE NOWAIT"), dict(id=rid))
            conn.execute(text("""
                UPDATE classroom_staff SET classroom_id=:sun WHERE org_id=:org AND user_id=:old
            """), dict(sun=seed.CLASS_SUN, org=seed.ORG, old=seed.TEACHER))
            if replacement:
                conn.execute(text("""
                    UPDATE classroom_staff SET classroom_id=:star WHERE org_id=:org AND user_id=:new
                """), dict(star=seed.CLASS_STAR, org=seed.ORG, new=replacement))
        calls.append("[TEST] classified")
        return {"out_of_scope_kind": "other_teacher"}

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: SimpleNamespace(json=classify))
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    anyio.run(tasks)
    assert calls == ["[TEST] classified"]
    card, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "consult_slots"]
    assert card["assignee_id"] == replacement
    assert card["status"] == ("pending" if replacement else "unassigned")
    with seeded_db.connect() as conn:
        req = ports.get_request(conn, seed.ORG, rid)
        assert (req["assignee_id"], req["status"]) == (replacement, "escalated")
        review = conn.execute(text("SELECT assignee_id,status FROM agent_reviews WHERE card_id=:id"),
                              dict(id=card["id"])).one()
        assert tuple(review) == (replacement, card["status"])
        assert not conn.scalar(text("SELECT 1 FROM consultation_slots WHERE card_id=:id"), dict(id=card["id"]))
    for path in (f"cards/{card['id']}", f"requests/{rid}"):
        assert db_client.get(f"{BASE}/{path}", headers=auth(seed.TEACHER)).status_code in (403, 404)
        if replacement:
            assert db_client.get(f"{BASE}/{path}", headers=auth(replacement)).status_code == 200


def test_director_instruction_opens_manual_reply_and_parent_can_continue(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued(BODY, "consultation")
    anyio.run(tasks)
    before = cards_of(seeded_db, rid)
    confirmation, = [c for c in before if c["kind"] == "consult_slots"]
    report, = [c for c in before if c["kind"] == "director_report"]
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT 1 FROM consultation_slots WHERE card_id=:id"), dict(id=confirmation["id"]))
        assert len(ports.messages(conn, seed.ORG, rid)) == 2
    instructed = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                                json=dict(version=report["version"], instruction="[TEST] 희망일을 직접 여쭤봐 주세요."))
    assert instructed.status_code == 200, instructed.text
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert (reply["assignee_id"], reply["draft"]["text"]) == (seed.TEACHER, "")
    assert next(c for c in cards_of(seeded_db, rid) if c["id"] == confirmation["id"])["status"] == "pending"
    with seeded_db.connect() as conn:
        assert len(ports.messages(conn, seed.ORG, rid)) == 2  # 지시만으로 발송하지 않는다.
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=rid))
    sent = decide(db_client, reply["id"], "edit_approve", version=reply["version"],
                  edited_content={"text": "[TEST] 담임 상담을 원하시면 희망일을 알려 주세요."})
    assert sent.status_code == 200, sent.text
    assert sent.json()["request"]["status"] == "needs_info"
    message = f"[TEST] {future_day()}에 담임 선생님과 상담하고 싶어요."
    continued = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json=dict(body=message))
    assert continued.status_code == 201, continued.text
    with seeded_db.connect() as conn:
        messages = ports.messages(conn, seed.ORG, rid)
        assert [(m["sender_role"], m["body"]) for m in messages[-2:]] == [
            ("teacher", "[TEST] 담임 상담을 원하시면 희망일을 알려 주세요."), ("parent", message)]
        assert ports.get_request(conn, seed.ORG, rid)["status"] == "received"
        assert conn.scalar(text("""
            SELECT 1 FROM agent_dispatch WHERE incident_id=:rid AND input_version=:version AND seq IS NULL
        """), dict(rid=rid, version=messages[-1]["id"])) == 1
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=rid))


def test_instruction_keeps_real_consultation_candidates(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued(f"[TEST] {future_day()} 담임 상담 희망", "consultation")
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    # 기존 후보가 있는 카드는 여전히 원장 지시 뒤 같은 카드로 진행한다.
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:id"), dict(id=rid))
        slots = conn.execute(text("SELECT id,status FROM consultation_slots WHERE card_id=:id ORDER BY id"),
                             dict(id=card["id"])).all()
        assert slots
    escalated = decide(db_client, card["id"], "escalate", version=card["version"])
    assert escalated.status_code == 200, escalated.text
    report, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "director_report"]
    result = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                           json=dict(version=report["version"], instruction="[TEST] 기존 후보로 안내해 주세요."))
    assert result.status_code == 200, result.text
    assert not any(c["kind"] == "reply_draft" for c in cards_of(seeded_db, rid))
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT id,status FROM consultation_slots WHERE card_id=:id ORDER BY id"),
                            dict(id=card["id"])).all() == slots


def test_legacy_other_teacher_keeps_original_flow(seeded_db, monkeypatch):
    switch(monkeypatch, "legacy")
    rid, tasks = queued(BODY, "consultation")
    switch(monkeypatch, "a")
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert (card["kind"], card["assignee_id"]) == ("consult_slots", seed.TEACHER)
    with seeded_db.connect() as conn:
        assert ports.get_request(conn, seed.ORG, rid)["status"] == "needs_info"
        assert [m["body"] for m in ports.messages(conn, seed.ORG, rid)[1:]] == [OUT_OF_SCOPE_MESSAGES["other_teacher"]]
        assert conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id"), dict(id=card["id"])) > 0
        assert not conn.scalar(text("SELECT 1 FROM agent_reviews WHERE card_id=:id"), dict(id=card["id"]))
