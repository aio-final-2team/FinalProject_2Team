"""[TEST] A의 상한은 프롬프트에만 적용하며 이전 방식의 입력과 원본은 보존한다."""

from types import SimpleNamespace

from sqlalchemy import text

from agents.graphs import daily_note
from app.core.constants import REJECTION_REASON_LABELS
from app.mock import seed
from app.modules.daily_notes import runner
from app.modules.documents import answer
from app.modules.memories import memories
from app.modules.requests import commands, redraft
from tests.integration.db.test_a_reply import start
from tests.integration.db.test_mt_mem_scale import MARKER, MESSAGE, ORG, grow, note_entry


def test_active_rules_filter_before_limit(seeded_db):
    with seeded_db.begin() as conn:
        rid = start(conn, body=MESSAGE)
        grow(conn, rid, 0, 100)
        rules = memories.active_rules(conn, ORG, seed.TEACHER, prompt_limits=True)
        assert len(rules) == len(REJECTION_REASON_LABELS)
        assert rules[-1]["reason_code"] == "test_100"
        slot, = memories.active_rules(conn, ORG, seed.TEACHER, ["slot_unavailable"], prompt_limits=True)
        assert slot["reason_code"] == "slot_unavailable"
        assert conn.scalar(text("SELECT count(*) FROM memory_rules WHERE status='active'")) == 100
        assert len(memories.active_rules(conn, ORG, seed.TEACHER)) == 100


def test_no_care_note_reaches_the_daily_note_writer(seeded_db):
    """분류가 있든 없든 확인한 돌봄 메모는 알림장을 쓰는 AI에 가지 않아요."""
    sent = []
    with seeded_db.begin() as conn:
        rid = start(conn, body=MESSAGE)
        grow(conn, rid, 0, 8)
        grow(conn, rid, 8, 16, safety=False)
        for entry in (note_entry(), {k: v for k, v in note_entry().items() if k != "target"}):
            payload = runner._payload(conn, entry)
            child = next(c for c in payload["children"] if c["child_id"] == str(seed.CHILD))
            daily_note.write(SimpleNamespace(json=lambda *prompt: sent.append(prompt) or {"child": ""}), payload, child, [])
    assert len(sent) == 2 and all(f"{MARKER} tone" in str(prompt) and "care_note" not in str(prompt) for prompt in sent)


def test_legacy_reply_and_stored_messages_are_complete(seeded_db, monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "")
    with seeded_db.begin() as conn:
        rid = start(conn, body=MESSAGE)
        version = grow(conn, rid, 0, 100)
        req = commands.get_request(conn, ORG, rid)
        legacy, _ = redraft.conversation(conn, req)
        full, rows = redraft.conversation(conn, req, input_version=version)
        assert len(rows) == legacy.count(MESSAGE) == full.count(MESSAGE) == 100
        assert MARKER not in str(conn.scalars(text("SELECT detail FROM events")).all())
    assert set(answer.references(req)) == {"memories", "preferences", "prior_answer"}  # 돌봄 메모는 문의 답변에 보내지 않아요.
