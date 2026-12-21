"""이력 저장·기존 화면/알림·0055 이전과 되돌리기를 실제 PostgreSQL로 확인해요."""

import importlib.util
import json
from pathlib import Path
from uuid import uuid4

from alembic import command
import pytest
from sqlalchemy import text

from app.core.field_crypto import keyring, reset_keyring
from app.core.pii_fields import event_query, event_write, pii_text, split_event_detail
from app.mock import seed

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')

ROOT = Path(__file__).resolve().parents[3]
MARKER = '[TEST] 이력-인계자-반려-정정-재배정'
PACK = "jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail"


def migration():
    spec = importlib.util.spec_from_file_location('event_migration', ROOT/'apps/api/migrations/versions/0055_pii_event_details.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_matches_frozen_policy_and_preserves_510_rows(seeded_db, alembic_config):
    command.downgrade(alembic_config, '0054')
    detail = {'request_id': str(uuid4()), 'version': 2, 'message_id': '3', 'code': 'UPSTREAM_UNAVAILABLE',
              'withdrawn': True, 'pickup_snapshot': {'pickup_name': MARKER}, 'reason': MARKER,
              'reason_text': MARKER, 'preferred_times': MARKER, 'queue_wait_ms': 17,
              'instruction': MARKER, 'future': {'nested': [MARKER, 42, None]}}
    assert migration().split(detail) == split_event_detail(detail)
    with seeded_db.begin() as conn:
        conn.execute(text('INSERT INTO events(org_id,actor_type,action,detail) SELECT :org,\'system\',\'checked\',CAST(:detail AS jsonb) FROM generate_series(1,510)'),
                     {'org': seed.ORG, 'detail': json.dumps(detail)})
        conn.execute(text("INSERT INTO events(id,org_id,actor_type,action,detail) OVERRIDING SYSTEM VALUE VALUES (-5,:org,'system','checked',CAST(:detail AS jsonb))"),
                     {'org': seed.ORG, 'detail': json.dumps(detail)})
        before = list(conn.execute(text('SELECT * FROM events ORDER BY id')).mappings())
    command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        assert list(conn.execute(event_query('SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,'+PACK+',created_at,daily_note_id FROM events ORDER BY id')).mappings()) == before
        for row in conn.execute(text('SELECT detail,secure_detail FROM events')):
            assert not split_event_detail(row.detail)[1]
            assert MARKER not in str(row.detail) and row.secure_detail.startswith('enc:v1:')
    command.downgrade(alembic_config, '0054')
    with seeded_db.connect() as conn:
        assert list(conn.execute(text('SELECT * FROM events ORDER BY id')).mappings()) == before
    command.upgrade(alembic_config, 'head')


@pytest.mark.parametrize('direction', ['upgrade', 'downgrade'])
def test_keys_required_even_without_events(db_engine, alembic_config, monkeypatch, direction):
    command.upgrade(alembic_config, 'head')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    if direction == 'upgrade':
        command.downgrade(alembic_config, '0054')
    try:
        with monkeypatch.context() as patch:
            for name in ('PII_KEYS', 'PII_ACTIVE_KEY', 'PII_INDEX_KEY'):
                patch.delenv(name, raising=False)
            reset_keyring()
            with pytest.raises(RuntimeError, match='PII_KEYS'):
                getattr(command, direction)(alembic_config, 'head' if direction == 'upgrade' else '0054')
    finally:
        reset_keyring()
        keyring()
    with db_engine.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == ('0054' if direction == 'upgrade' else '0056')
    command.upgrade(alembic_config, 'head')


def test_corrupt_ciphertext_rolls_back_downgrade(seeded_db, alembic_config):
    with seeded_db.begin() as conn:
        event_write(conn, "INSERT INTO events(org_id,actor_type,action,detail,secure_detail) VALUES (:org,'system','checked',CAST(:detail AS jsonb),:secure_detail)",
                    {'org': seed.ORG, 'detail': json.dumps({'reason': MARKER})})
        conn.execute(text("UPDATE events SET secure_detail='enc:v1:broken:AA==' WHERE id=(SELECT max(id) FROM events)"))
        before = list(conn.execute(text('SELECT id,detail,secure_detail FROM events ORDER BY id')))
    with pytest.raises(Exception):
        command.downgrade(alembic_config, '0054')
    with seeded_db.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0056'
        assert list(conn.execute(text('SELECT id,detail,secure_detail FROM events ORDER BY id'))) == before


@pytest.mark.parametrize('design', ['a', 'legacy'])
def test_care_api_and_notifications_preserve_private_details(db_client, seeded_db, monkeypatch, design):
    from dataclasses import replace
    from app.core import config
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design=design))
    def login(who):
        result = db_client.post('/api/v1/auth/login', json={'login_id': who, 'password': 'demo1234'})
        assert result.status_code == 200, result.text
        return {'Authorization': 'Bearer '+result.json()['access_token']}
    parent, teacher = login('parent01'), login('teacher01')
    created = db_client.post('/api/v1/requests', headers=parent, json={
        'client_request_id': str(uuid4()), 'type': 'pickup', 'body': MARKER,
        'child_id': str(seed.CHILD), 'pickup_name': MARKER, 'pickup_relation': '이모'})
    assert created.status_code == 202, created.text
    rid = created.json()['request']['id']
    confirmed = db_client.post(f'/api/v1/requests/{rid}/care-decisions', headers=teacher,
                              json={'decision': 'confirm', 'version': 1})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()['care']['pickup_name'] == MARKER
    rejected = db_client.post(f'/api/v1/requests/{rid}/care-decisions', headers=teacher,
                             json={'decision': 'reject', 'version': 1, 'reason_text': MARKER})
    assert rejected.status_code == 200, rejected.text
    detail = db_client.get(f'/api/v1/requests/{rid}', headers=parent)
    assert detail.status_code == 200, detail.text
    assert detail.json()['rejection']['reason_text'] == MARKER
    with seeded_db.connect() as conn:
        details = list(conn.scalars(event_query('SELECT '+PACK+' FROM events WHERE request_id=:id'), {'id': rid}))
        assert any(d.get('pickup_snapshot', {}).get('pickup_name') == MARKER for d in details)
        assert any(d.get('reason_text') == MARKER for d in details)
        assert any(MARKER in body for body in conn.scalars(pii_text("SELECT body FROM notifications WHERE request_id=:id AND kind='care_rejected'", reads=('notifications.body',)), {'id': rid}))
        assert all(MARKER not in str(row) for row in conn.execute(text('SELECT detail,secure_detail FROM events WHERE request_id=:id'), {'id': rid}))


def test_seeds_metrics_and_restore_remain_readable(seeded_db):
    from db.seeds import history, consultations, memories, documents
    from app.maintenance import after_restore
    from app.modules.daily_notes.runner import batch_event, incident_state
    with seeded_db.begin() as conn:
        for seeder in (documents.seed_documents, memories.seed_memories, consultations.seed_consultations):
            seeder(conn)
        history.seed_history(conn, write_media=False)
        key = conn.scalar(text("SELECT subject_id FROM cards WHERE subject_type='daily_note_batch' LIMIT 1"))
        assert key is not None
        batch_event(conn, key, 'tool_failed', 'system', failure_reason=MARKER)
        batch_event(conn, key, 'agent_requeued', 'system', trigger='auto_retry', retry_count=1)
        batch_event(conn, key, 'drafted', 'agent', queue_wait_ms=4, draft_failed=0)
        retry, elapsed = incident_state(conn, key)
        assert retry >= 1 and isinstance(elapsed, int)
        exported = after_restore.export(conn, conn.scalar(text("SELECT now()-interval '10 years'")))
        first = after_restore.apply(conn, exported)
        second = after_restore.apply(conn, exported)
        assert first['events'] == second['events'] == 0
        for detail, secure in conn.execute(text('SELECT detail,secure_detail FROM events')):
            assert not split_event_detail(detail)[1]
            assert MARKER not in str(detail) and MARKER not in (secure or '')


def test_restore_reapplies_private_details_once(seeded_db):
    from app.maintenance import after_restore
    with seeded_db.begin() as conn:
        event_id = event_write(conn, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
            VALUES (:org,'system','feed_post_deleted',CAST(:detail AS jsonb),:secure_detail) RETURNING id""",
            {'org': seed.ORG, 'detail': {'reason': MARKER, 'attempt': 1}}).scalar_one()
        exported = after_restore.export(conn, conn.scalar(text("SELECT now()-interval '1 minute'")))
        conn.execute(text('DELETE FROM events WHERE id=:id'), {'id': event_id})
        assert after_restore.apply(conn, exported)['events'] == 1
        # PG JSONB의 숫자 동등 비교(1=1.0)도 복원 중복 판정에 그대로 적용해요.
        target = next(e for e in exported['events'] if e['detail'].get('reason') == MARKER)
        target['detail']['attempt'] = 1.0
        assert after_restore.apply(conn, exported)['events'] == 0
        detail, secure = conn.execute(text('SELECT detail,secure_detail FROM events ORDER BY id DESC LIMIT 1')).one()
        assert MARKER not in str(detail) and MARKER not in secure
        assert conn.scalar(event_query('SELECT '+PACK+' FROM events ORDER BY id DESC LIMIT 1')) == {'reason': MARKER, 'attempt': 1}


def test_legacy_failed_graph_seals_error_write(seeded_db):
    """관리자 E4 검수: 예외 repr도 ERROR write에 평문으로 남지 않아야 해요."""
    import psycopg
    from psycopg.rows import dict_row
    from langgraph.graph import END, START, StateGraph
    from app.core.field_crypto import decrypt_bytes
    from app.core.pii_checkpoints import PiiPostgresSaver

    def fail(state):
        raise RuntimeError(MARKER)

    with psycopg.connect(seeded_db.url.set(drivername='postgresql').render_as_string(hide_password=False),
                          autocommit=True, row_factory=dict_row) as pg:
        saver = PiiPostgresSaver(pg)
        saver.setup()
        builder = StateGraph(dict)
        builder.add_node('fail', fail)
        builder.add_edge(START, 'fail')
        builder.add_edge('fail', END)
        graph = builder.compile(checkpointer=saver)
        config = {'configurable': {'thread_id': str(uuid4())}}
        with pytest.raises(RuntimeError) as raised:
            graph.invoke({'request_id': str(uuid4())}, config)
        assert str(raised.value) == MARKER
        writes = pg.execute('SELECT channel,blob FROM checkpoint_writes WHERE thread_id=%s',
                            (config['configurable']['thread_id'],)).fetchall()
        assert any(row['channel'] == '__error__' for row in writes)
        assert all(MARKER.encode() not in row['blob'] and row['blob'].startswith(b'YCE1') for row in writes)
        error = next(row for row in writes if row['channel'] == '__error__')
        assert MARKER.encode() in decrypt_bytes(error['blob'], field='checkpoint_writes.blob')
        assert saver.get_tuple(config).pending_writes
