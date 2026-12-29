"""TEST_DATABASE_URL을 준 전용 DB만 사용한다. up/down 시험은 스키마를 지운다."""

import os
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core import db

ROOT = Path(__file__).resolve().parents[1]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """DB 시험이 CI 목록에서 빠지면 조용히 건너뛰지 않고 실패로 알려요."""
    report = yield
    if report.skipped and not hasattr(report, "wasxfail"):
        from tools.ci_tests import missing_from_db_jobs

        if message := missing_from_db_jobs(item.nodeid, str(report.longrepr)):
            report.outcome, report.longrepr = "failed", message
    return report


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

    command.upgrade(alembic_config, "head")
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE organizations, purged_orgs, menu_item_links, menu_name_reads CASCADE"))
        seed_demo(connection)
    yield db_engine
    # 요청 그래프가 부르는 PostgresSaver.setup()은 체크포인트 표를 public에 만든다. 마이그레이션 표 개수
    # 시험이 시험 순서에 따라 그 표까지 세지 않게, 쓴 시험이 끝날 때 치운다.
    with db_engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS checkpoint_writes, checkpoint_blobs, checkpoints, "
                                "checkpoint_migrations"))


@pytest.fixture
def ai_draft(monkeypatch):
    """[TEST] AI가 초안을 써 둔 카드에서 시작해요. 답변 작성기를 끈 시험은 초안이 비고, 빈 초안은 그대로 승인할 수 없어요."""
    from app.modules.requests import agent_stub

    original = agent_stub.new_card

    def new_card(connection, req, kind, assignee, draft=None, *, check=None, evidence=None):
        # 작성기가 없어 넘어온 빈 카드(attempt 0)만 채워요. 시험이 작성기를 켰으면 그 결과를 그대로 둬요.
        if kind == "reply_draft" and (check or {}).get("attempt") == 0 and not agent_stub.graph_enabled():
            draft = {**(draft or {}), "text": "[TEST] AI가 써 둔 초안이에요."}
            check = {"passed": True, "issues": [], "attempt": 1}
        return original(connection, req, kind, assignee, draft, check=check, evidence=evidence)

    monkeypatch.setattr(agent_stub, "new_card", new_card)
