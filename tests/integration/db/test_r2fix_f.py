"""[TEST] 답변 시험도 실제 접수와 같은 저장 경계를 사용한다."""

from unittest.mock import Mock

import pytest
from sqlalchemy import text

from agents.graphs import answer, dispatch
from app.mock import seed
from app.modules.requests import commands
from tests.integration.db import test_a_reply as reply
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_note_record_lock import observation_clock as observation_clock
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_request_lock_timeout import cards_of


@pytest.fixture
def evidence(seeded_db, monkeypatch):
    reply.upload(f"{reply.EVENT} {reply.QUOTE}")

    def write(data):
        chunk = next(c for c in data["chunks"] if reply.QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=reply.QUOTE)])

    reply.model(monkeypatch, write)


def test_reply_can_be_approved(db_client, seeded_db, evidence):
    with seeded_db.begin() as conn:
        rid = reply.start(conn)
    reply.run(seeded_db, rid)
    card, = cards_of(seeded_db, rid)
    assert card["check_result"]["passed"]
    assert decide(db_client, card["id"]).status_code == 200


def test_director_can_instruct(db_client, seeded_db):
    with seeded_db.begin() as conn:
        rid = reply.start(conn, body="[TEST] 아이가 다쳤어요")
    reply.run(seeded_db, rid)
    report, = cards_of(seeded_db, rid)
    assert report["kind"] == "director_report"
    response = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 직접 확인해 주세요."))
    assert response.status_code == 200


def test_consult_saves_proposed_slots(seeded_db):
    day = future_day()
    with seeded_db.begin() as conn:
        rid = reply.start(conn, "consultation", f"[TEST] {day} 상담 희망")
    reply.run(seeded_db, rid)
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots" and "slots" not in card["draft"]
    with seeded_db.connect() as conn:
        assert 1 <= conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                                dict(id=card["id"])) <= 3


def test_followup_before_save_discards_old_review(seeded_db, evidence, monkeypatch):
    with seeded_db.begin() as conn:
        rid = reply.start(conn)
    save = dispatch._save

    def followup(owners, event, claim, result, inputs):
        assert result.cards[0].payload["check_result"]["passed"]
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 아이가 다쳤어요")
        save(owners, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", followup)
    reply.run(seeded_db, rid)
    assert not cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, ORG, rid)) == 2
        assert not conn.scalar(text("SELECT 1 FROM agent_reviews WHERE incident_id=:id"), dict(id=rid))


@pytest.mark.parametrize("latest,questions", [
    ("식단?", ["식단?"]),
    ("식단은\n어떻게 되나요? 준비물은?", ["식단은\n어떻게 되나요?", " 준비물은?"]),
])
def test_only_latest_parent_questions(db_client, seeded_db, evidence, monkeypatch, latest, questions):
    with seeded_db.begin() as conn:
        rid = reply.start(conn, body=f"[TEST] {reply.EVENT} 준비물?")
    reply.run(seeded_db, rid)
    card, = cards_of(seeded_db, rid)
    previous = "몇 시인가요?"
    response = decide(db_client, card["id"], "edit_approve", edited_content={"text": previous})
    assert response.status_code == 200, response.text
    with seeded_db.begin() as conn:
        mid = commands.append_message(conn, ORG, rid, seed.PARENT, latest)
        dialogue = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
    write = Mock(wraps=answer.write_answer)
    monkeypatch.setattr(answer, "write_answer", write)
    reply.model(monkeypatch, lambda data: dict(text="", evidence=[], no_evidence=True))
    results = reply.run(seeded_db, rid)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""
            SELECT evidence_start, evidence_end FROM agent_dispatch
            WHERE incident_id=:rid AND input_version=:mid AND seq IS NOT NULL ORDER BY seq
        """), dict(rid=rid, mid=mid)).all()
    assert [dialogue[a:b] for a, b in rows] == questions
    assert [call.args[0] for call in write.call_args_list] == questions
    assert all(result.cards[0].payload["previous_text"] == previous for result in results)


@pytest.mark.parametrize("deleted", [True, False])
def test_observation_at_save(seeded_db, monkeypatch, deleted, observation_clock):
    from app.modules.daily_records import records
    from tests.integration.db.test_a_sources import PARENT

    question = "[TEST] 오늘 친구랑 잘 지냈나요?"
    with seeded_db.begin() as conn:
        rid = reply.start(conn, body=question)
        conn.execute(text("UPDATE request_messages SET created_at=:at WHERE request_id=:rid"),
                     dict(at=observation_clock, rid=rid))
        ref = conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 같이 그림을 그렸어요',:teacher) RETURNING id
        """), dict(org=ORG, room=PARENT.classroom_id, child=seed.CHILD, day=observation_clock.date(), teacher=seed.TEACHER))
    quote = "그림을 그렸어요"
    reply.model(monkeypatch, lambda data: dict(text=quote, evidence=[
        dict(chunk_id=None, source="daily_record", record_id=str(ref), quote=quote)]))
    save = dispatch._save

    def before_save(owners, event, claim, result, inputs):
        draft, = result.cards
        assert draft.payload["check_result"]["passed"]
        assert draft.payload["evidence"][0]["record_id"] == str(ref)
        if deleted:
            with seeded_db.begin() as conn:
                assert records.erase(conn, ORG, ref) == 1
        save(owners, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", before_save)
    plan = {"care_sources": [dict(tool="child_records", quote=question, args=dict(date=str(observation_clock.date())))]}
    reply.run(seeded_db, rid, Reader(plan))
    card, = cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        row = conn.execute(text("""
            SELECT r.payload,d.status,h.code FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            LEFT JOIN agent_holds h ON h.dispatch_id=d.id WHERE r.card_id=:id
        """), dict(id=card["id"])).one()
    if deleted:
        assert card["draft"]["text"] == "" and not card["draft"].get("record_evidence")
        assert not card["check_result"]["passed"] and not row.payload.get("text")
        assert (row.status, row.code) == ("held", "H3")
    else:
        assert card["draft"]["text"] == quote and card["check_result"]["passed"]
        assert card["draft"]["record_evidence"][0]["record_id"] == str(ref)
        assert (row.status, row.code) == ("done", None)
