"""[TEST] A의 상한은 프롬프트에만 적용하며 이전 방식의 입력과 원본은 보존한다."""

from collections import Counter

from sqlalchemy import text

from app.core.constants import CARE_NOTE_CATEGORIES, REJECTION_REASON_LABELS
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


def test_every_safety_note_is_sent_and_only_general_notes_are_limited(seeded_db):
    with seeded_db.begin() as conn:
        rid = start(conn, body=MESSAGE)
        grow(conn, rid, 0, 100)
        conn.execute(text("""
            INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
            SELECT :org,:owner,:child,'care_note',:marker || i,
                CASE WHEN i <= 10 THEN '{}'::jsonb ELSE jsonb_build_object('category','귀가') END,
                CASE WHEN i=21 THEN 'pending' ELSE 'confirmed' END
            FROM generate_series(1,21) i ORDER BY i
        """), dict(org=ORG, owner=seed.PARENT, child=seed.CHILD, marker=MARKER))
        entry = note_entry()

        def notes():
            payload = runner._payload(conn, entry)
            return next(c["care_notes"] for c in payload["children"] if c["child_id"] == str(seed.CHILD))

        selected = notes()
        assert Counter(row.get("category") for row in selected) == {**dict.fromkeys(CARE_NOTE_CATEGORIES, 25), "귀가": 35, None: 5}
        assert [row["content"] for row in selected[:2]] == [MARKER + "20", MARKER + "19"]
        assert [row["content"] for row in selected[-5:]] == [MARKER + str(i) for i in range(10, 5, -1)]
        assert not memories.load_child_notes(conn, ORG, seed.CHILD, seed.PARENT_OTHER)
        entry.pop("target")
        assert notes() == selected  # 관련 낱말이 없으면 이전 방식과 같은 입력이에요.
        assert conn.scalar(text("SELECT count(*) FROM memories WHERE kind='care_note'")) == 121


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
