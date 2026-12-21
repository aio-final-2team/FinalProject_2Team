"""E1 회전·E2 체크포인트와 성능 시드의 저장 경계를 함께 확인해요."""

import base64
import os
from uuid import uuid4

from langgraph.checkpoint.base import empty_checkpoint
from langgraph.constants import ERROR
from sqlalchemy import text

from app.core import field_crypto as crypto
from app.core.pii_checkpoints import PiiPostgresSaver
from app.core.pii_fields import decode_value
from app.maintenance.pii_rotate import rotate_database
from app.mock import seed
from db.seeds.performance import seed_inquiry_cards
from tests.integration.db.test_pii_json import connection


def test_rotation_covers_checkpoint_composite_keys_and_error_writes(seeded_db, monkeypatch):
    marker = "[TEST] 회전할 실패 예외"
    config = {"configurable": {"thread_id": str(uuid4())}}
    try:
        with connection(seeded_db) as raw:
            saver = PiiPostgresSaver(raw)
            saver.setup()
            checkpoint = empty_checkpoint()
            checkpoint["channel_values"] = {"body": marker}
            checkpoint["channel_versions"] = {"body": "1"}
            saved = saver.put(config, checkpoint, {"source": marker}, {"body": "1"})
            saver.put_writes(saved, [(ERROR, RuntimeError(marker))], "task")
        monkeypatch.setenv("PII_KEYS", os.environ["PII_KEYS"] + ",next:" + base64.b64encode(b"C" * 32).decode())
        monkeypatch.setenv("PII_ACTIVE_KEY", "next")
        crypto.reset_keyring()
        with seeded_db.begin() as conn:
            rotate_database(conn, batch_size=1, reindex=True)
        monkeypatch.setenv("PII_KEYS", "next:" + base64.b64encode(b"C" * 32).decode())
        crypto.reset_keyring()
        with connection(seeded_db) as raw:
            restored = PiiPostgresSaver(raw).get_tuple(saved)
            assert restored.checkpoint["channel_values"]["body"] == marker
            assert marker in str(restored.pending_writes)
        with seeded_db.connect() as conn:
            values = conn.scalars(text("SELECT blob FROM checkpoint_writes")).all()
            assert values and all(marker.encode() not in bytes(value) for value in values)
    finally:
        crypto.reset_keyring()


def test_performance_seed_seals_card_drafts(seeded_db):
    with seeded_db.begin() as conn:
        seed_inquiry_cards(conn, seed.TEACHER)
        drafts = conn.scalars(text("SELECT draft FROM cards WHERE draft IS NOT NULL")).all()
        matching = [value for value in drafts if decode_value(value, "cards.draft").get("body") == "[TEST] 성능 시험 초안"]
        assert matching and all("성능 시험 초안" not in str(value) for value in matching)
