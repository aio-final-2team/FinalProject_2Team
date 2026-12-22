"""한 작업이 연결을 쥔 채 하나를 더 빌리면 몰릴 때 서로 기다리다 멈춰요. 연결 하나로도 끝나는지 확인해요."""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine

from app.core import consents, db, users
from app.mock import seed
from app.modules.daily_notes import review
from app.modules.requests import commands
from tests.integration.db.test_cards import BASE, auth


@pytest.fixture
def one_connection(db_client, monkeypatch):
    engine = create_engine(db.database_url(), pool_size=1, max_overflow=0, pool_timeout=3,
                           connect_args={"options": "-c timezone=Asia/Seoul"})
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    yield db_client
    engine.dispose()


def test_user_checks_reuse_the_held_connection(one_connection):
    with db.transaction() as conn:
        teacher = users.get_user(seed.TEACHER, conn)
        assert teacher.id == commands._user(conn, seed.ORG, seed.TEACHER, "teacher").id
        assert seed.CLASS_STAR in users.classroom_ids_of(seed.TEACHER, connection=conn)
        assert seed.TEACHER in {row["id"] for row in users.teachers_of(seed.ORG, connection=conn)}
        assert seed.CHILD in {child.id for child in users.children_of(seed.PARENT, conn)}
        consents.require_complete(teacher, conn)
        assert review.user_scope(conn, teacher, seed.CLASS_STAR).actor_id == seed.TEACHER


def test_request_and_daily_note_finish_with_one_connection(one_connection):
    created = one_connection.post(BASE + "/requests", headers=auth(seed.PARENT), json={
        "client_request_id": str(uuid4()), "type": "complaint", "body": "[TEST] 일반 요청", "child_id": str(seed.CHILD)})
    assert created.status_code == 202, created.text
    from tests.integration.db.test_daily_notes_runner import batch
    drafted = one_connection.post(BASE + "/daily-notes/drafts", headers=auth(seed.TEACHER), json={
        **batch(), "activities": "[TEST] 블록 놀이", "supplies": "내일 실내화"})
    assert drafted.status_code == 202, drafted.text
    status = one_connection.get(f"{BASE}/daily-notes/drafts/{drafted.json()['input_id']}", headers=auth(seed.TEACHER)).json()
    assert status["draft_status"] == "succeeded", status
