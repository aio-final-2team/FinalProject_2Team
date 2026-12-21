"""TEST_DATABASE_URL을 준 전용 DB만 사용한다. up/down 시험은 스키마를 지운다."""

import base64
import os
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core import db

ROOT = Path(__file__).resolve().parents[1]

if Path("/dev/shm").is_dir():
    os.environ.setdefault("TMPDIR", "/dev/shm")  # 시험 전용 메모리 임시 저장소.

# CI·로컬 시험 전용 고정 키. 운영이나 실제 데이터에 사용하지 않는다.
os.environ.setdefault("PII_KEYS", "test:" + base64.b64encode(b"A" * 32).decode())
os.environ.setdefault("PII_ACTIVE_KEY", "test")
for _role in ("APP", "BUS", "MIGRATION", "BACKUP", "SUPPORT"):
    os.environ.setdefault(f"DB_{_role}_PASSWORD", f"test-only-pii-{_role.lower()}")
os.environ.setdefault("PII_INDEX_KEY", base64.b64encode(b"B" * 32).decode())
os.environ.setdefault("BACKUP_KEY", "test-only-backup-key-separate-from-pii-0123456789")


@pytest.fixture(scope="session")
def db_engine():
    value = os.getenv("TEST_DATABASE_URL")
    if not value:
        pytest.skip("TEST_DATABASE_URL이 없어 DB 시험을 건너뛰어요. tools/test_db.sh로 임시 DB를 띄워 주세요.")
    url = make_url(value)
    if url.host in ("localhost", "127.0.0.1", "::1") and (url.port or 5432) == 5432:
        pytest.fail("중앙 PG(5432)에서는 DB 시험을 실행할 수 없어요. tools/test_db.sh를 써 주세요.")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", value)
        db.get_engine.cache_clear()
        engine = db.get_engine()
        try:
            yield engine
        finally:
            engine.dispose()
            db.get_engine.cache_clear()


@pytest.fixture
def alembic_config(db_engine):
    return Config(str(ROOT / "apps/api/alembic.ini"))


@pytest.fixture
def seeded_db(db_engine, alembic_config):
    """각 시험의 가상 원을 새로 만든다. 외부 DB 주소 없이는 실행하지 않는다."""
    from alembic import command
    from sqlalchemy import text
    from db.seeds.demo import seed_demo

    # 시험 DB 최초 스키마 준비의 모델 사전검사는 시험 전용 벡터로 수행해요.
    from app.modules.documents import embedding
    from app.core.field_crypto import reset_keyring
    reset_keyring()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(embedding, 'enabled', lambda: True)
        patch.setattr(embedding, 'embed', lambda values: [[1.0]+[0.0]*1023 for _ in values])
        command.upgrade(alembic_config, "head")
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE organizations, purged_orgs, accounts, phone_verifications CASCADE"))
        seed_demo(connection)
    yield db_engine
    # 요청 그래프가 부르는 PostgresSaver.setup()은 체크포인트 표를 public에 만든다. 마이그레이션 표 개수
    # 시험이 시험 순서에 따라 그 표까지 세지 않게, 쓴 시험이 끝날 때 치운다.
    with db_engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS checkpoint_writes, checkpoint_blobs, checkpoints, "
                                "checkpoint_migrations"))


@pytest.fixture
def pii_migration_vectors(monkeypatch):
    """이전 DB 판을 준비·복원하는 시험만 명시해서 사용하는 시험 전용 임베딩이에요."""
    from app.modules.documents import embedding
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    monkeypatch.setattr(embedding, 'embed', lambda texts: [[1.0]+[0.0]*1023 for _ in texts])
