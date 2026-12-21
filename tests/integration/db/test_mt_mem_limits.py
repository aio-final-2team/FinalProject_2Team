"""[TEST] A의 상한은 프롬프트에만 적용하며 이전 방식의 입력과 원본은 보존한다."""

from collections import Counter

from sqlalchemy import text
from app.core.pii_fields import pii_json

import json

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


def test_categories_do_not_crowd_out_each_other_or_general_notes(seeded_db):
    with seeded_db.begin() as conn:
        rid = start(conn, body=MESSAGE)
        grow(conn, rid, 0, 100)
        conn.execute(pii_json("""
            INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
            VALUES (:org,:owner,:child,'care_note',:content,CAST(:structured AS jsonb),:status)
        """, writes={'content': 'memories.content', 'structured': 'memories.structured'}), [dict(
            org=ORG, owner=seed.PARENT, child=seed.CHILD, content=MARKER + str(i),
            structured=json.dumps({} if i <= 10 else {"category": "귀가"}),
            status="pending" if i == 21 else "confirmed") for i in range(1, 22)])
        entry = note_entry()

        def notes():
            payload = runner._payload(conn, entry)
            return next(c["care_notes"] for c in payload["children"] if c["child_id"] == str(seed.CHILD))

        selected = notes()
        assert Counter(row.get("category") for row in selected) == {**dict.fromkeys(CARE_NOTE_CATEGORIES, 2), None: 5}
        assert [row["content"] for row in selected[:2]] == [MARKER + "20", MARKER + "19"]
        assert [row["content"] for row in selected[-5:]] == [MARKER + str(i) for i in range(10, 5, -1)]
        assert not memories.load_child_notes(conn, ORG, seed.CHILD, seed.PARENT_OTHER)
        entry.pop("target")
        assert len(notes()) == 115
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
    assert len(answer.references(req)["child_notes"]) == 100
