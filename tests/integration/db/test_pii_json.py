"""구조 데이터·0054·legacy 저장소의 실제 PostgreSQL 보호와 복원을 확인해요."""

import importlib.util
import json
from pathlib import Path
from uuid import uuid4

from alembic import command
import psycopg
from psycopg.rows import dict_row
import pytest
from sqlalchemy import text

from app.core.field_crypto import keyring, reset_keyring
from app.core.pii_checkpoints import PiiPostgresSaver
from app.core.pii_fields import FIELDS, decode_value, patch_json, pii_json, pii_text
from app.mock import seed

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')

ROOT = Path(__file__).resolve().parents[3]
MARKER = '[TEST] 개인정보-새로운-메모'


def migration():
    spec = importlib.util.spec_from_file_location('json_migration', ROOT / 'apps/api/migrations/versions/0054_pii_json.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def connection(engine):
    return psycopg.connect(engine.url.set(drivername='postgresql').render_as_string(hide_password=False),
                           autocommit=True, row_factory=dict_row)


def test_business_seeds_store_json_ciphertexts_and_preserve_ids(seeded_db, monkeypatch):
    from db.seeds import consultations, documents, history, memories, care_notes
    monkeypatch.setattr(memories.embedding, 'embed', lambda texts: [[1.0]+[0.0]*1023 for _ in texts])
    with seeded_db.begin() as conn:
        for seeder in (documents.seed_documents, memories.seed_memories, consultations.seed_consultations, care_notes.seed_care_notes):
            seeder(conn)
        history.seed_history(conn, write_media=False)
        checked = 0
        for spec in FIELDS:
            if spec.kind != 'json' or spec.table.startswith('checkpoint'):
                continue
            for value in conn.scalars(text(f'SELECT {spec.column} FROM {spec.table} WHERE {spec.column} IS NOT NULL')):
                decode_value(value, spec)
                checked += 1
        assert checked > 50
        entry = conn.execute(pii_json('SELECT * FROM daily_note_inputs LIMIT 1',
                             reads=('daily_note_inputs.child_memos',))).mappings().one()
        memo = [{'child_id': str(seed.CHILD), 'memo': MARKER}]
        conn.execute(pii_json('UPDATE daily_note_inputs SET child_memos=CAST(:value AS jsonb) WHERE id=:id',
                             writes={'value': 'daily_note_inputs.child_memos'}), {'value': memo, 'id': entry['id']})
        raw = conn.scalar(text('SELECT child_memos FROM daily_note_inputs WHERE id=:id'), entry)
        assert raw[0]['child_id'] == str(seed.CHILD) and MARKER not in str(raw)
        assert decode_value(raw, 'daily_note_inputs.child_memos') == memo
        cards = conn.execute(pii_json('SELECT id,draft FROM cards LIMIT 1', reads=('cards.draft',))).first()
        original = cards.draft
        patch_json(conn, 'cards.draft', 'id=:id', {'id': cards.id}, {'new_content_key': MARKER})
        saved = conn.scalar(text('SELECT draft FROM cards WHERE id=:id'), {'id': cards.id})
        assert MARKER not in str(saved)
        assert decode_value(saved, 'cards.draft') == dict(original, new_content_key=MARKER)


def test_0054_round_trip_covers_every_json_field_and_old_legacy_rows(seeded_db):
    from db.seeds import consultations, history, documents, memories, care_notes
    with seeded_db.begin() as conn:
        documents.seed_documents(conn)
        memories.seed_memories(conn)
        care_notes.seed_care_notes(conn)
        consultations.seed_consultations(conn)
        history.seed_history(conn, write_media=False)
    # A raw older saver supplies historical primitive/metadata/blob/write values.
    from langgraph.checkpoint.base import empty_checkpoint
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    cfg = {'configurable': {'thread_id': str(uuid4()), 'checkpoint_ns': ''}}
    with connection(seeded_db) as pg:
        old = PostgresSaver(pg, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
        old.setup()
    command.downgrade(migration_config := __import__('alembic.config', fromlist=['Config']).Config(str(ROOT/'apps/api/alembic.ini')), '0053')
    with connection(seeded_db) as pg:
        old = PostgresSaver(pg, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
        cp = empty_checkpoint()
        cp['channel_values'] = {'text': MARKER, 'object': {'nested': MARKER}}
        cp['channel_versions'] = {'text': '1', 'object': '1'}
        saved = old.put(cfg, cp, {'source': 'input', 'step': -1, 'private': MARKER}, cp['channel_versions'])
        old.put_writes(saved, [('response', {'text': MARKER})], 'task')
        from langgraph.checkpoint.serde.types import TASKS
        old.put_writes(saved, [(TASKS, {'text': MARKER})], 'pending-send')
        child = empty_checkpoint()
        child.update(v=3,channel_values=dict(cp['channel_values']),channel_versions=dict(cp['channel_versions']))
        saved = old.put(saved, child, {'source':'loop','step':0,'private':MARKER}, child['channel_versions'])
        before_cp = old.get_tuple(saved)
    with seeded_db.begin() as conn:
        dispatch = conn.execute(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,
                source_kind,source_id,classroom_id,trace_id)
            VALUES (:org,gen_random_uuid(),1,1,'event_check','schedule','event_check','test',:room,'[TEST]')
            RETURNING *"""), {'org':seed.ORG,'room':seed.CLASS_STAR}).mappings().one()
        conn.execute(pii_text("""INSERT INTO agent_holds(org_id,dispatch_id,code,reason,evidence)
            VALUES (:org_id,:id,'H1',:reason,'[]')""", writes={'reason':'agent_holds.reason'}), dict(dispatch,reason=MARKER))
        conn.execute(text("""INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,role,kind,purpose)
            VALUES (:org_id,:id,:incident_id,1,1,:classroom_id,'schedule','director_report','test')"""), dispatch)
        conn.execute(text("""INSERT INTO event_checks(org_id,dispatch_id,classroom_id,event_key,facts,conflicts,source_version)
            VALUES (:org_id,:id,:classroom_id,:key,'[]','[]',1)"""), dict(dispatch,key=MARKER))
        conn.execute(text("""INSERT INTO class_missed_reads(org_id,classroom_id,guardian_id,summary)
            VALUES (:org,:room,:parent,CAST(:summary AS jsonb)) ON CONFLICT (classroom_id,guardian_id) DO UPDATE SET summary=EXCLUDED.summary"""),
            {'org':seed.ORG,'room':seed.CLASS_STAR,'parent':seed.PARENT,'summary':json.dumps([MARKER]*3)})
        conn.execute(text("""INSERT INTO daily_note_sent_versions(org_id,note_id,version,content,sent_at)
            SELECT org_id,id,version,content,now() FROM daily_notes ON CONFLICT DO NOTHING"""))
        conn.execute(text("UPDATE daily_notes SET status='draft'"))
        for f in migration().FIELDS:
            if f.kind != 'json' or f.table == 'checkpoints':
                continue
            if f.name == 'class_missed_reads.summary':
                value = [MARKER]*3
            elif f.name == 'daily_note_inputs.child_memos':
                value = [{'child_id':str(seed.CHILD),'memo':MARKER}]
            elif f.name in ('daily_note_inputs.activity_items','daily_notes.open_checks','agent_holds.evidence','event_checks.facts','event_checks.conflicts'):
                value = [{'id':1,'text':MARKER,'future':{'new':MARKER}}]
            else:
                value = {'future':{'new':MARKER},'text':MARKER}
            assert conn.execute(text(f'UPDATE {f.table} SET {f.column}=CAST(:value AS jsonb)'), {'value':json.dumps(value)}).rowcount > 0, f.name
    with seeded_db.begin() as conn:
        nullable = list(conn.scalars(text('SELECT id FROM cards ORDER BY id LIMIT 2')))
        assert len(nullable) == 2
        conn.execute(text('UPDATE cards SET check_result=NULL WHERE id=:id'), {'id':nullable[0]})
        conn.execute(text("UPDATE cards SET check_result='null'::jsonb WHERE id=:id"), {'id':nullable[1]})
        nulls = dict(conn.execute(text('SELECT id,check_result IS NULL FROM cards WHERE id=ANY(:ids)'), {'ids':nullable}).all())
    with seeded_db.connect() as conn:
        before = {(f.table, f.column): list(conn.scalars(text(f'SELECT {f.column} FROM {f.table} ORDER BY {f.column}::text')))
                  for f in migration().FIELDS if f.kind == 'json' and f.table != 'checkpoints'}
    command.upgrade(migration_config, '0054')
    with seeded_db.connect() as conn:
        assert dict(conn.execute(text('SELECT id,check_result IS NULL FROM cards WHERE id=ANY(:ids)'), {'ids':nullable}).all()) == nulls
        for f in migration().FIELDS:
            if f.kind == 'json' and f.table != 'checkpoints':
                values = list(conn.scalars(text(f'SELECT {f.column} FROM {f.table}')))
                assert all(MARKER not in json.dumps(value,ensure_ascii=False) for value in values), f.name
                assert sorted((json.dumps(decode_value(value,f),sort_keys=True) for value in values)) == sorted(json.dumps(value,sort_keys=True) for value in before[(f.table,f.column)])
    with connection(seeded_db) as pg:
        new = PiiPostgresSaver(pg)
        restored = new.get_tuple(saved)
        assert restored == before_cp
        for table, column in [('checkpoints','checkpoint'), ('checkpoints','metadata'), ('checkpoint_blobs','blob'), ('checkpoint_writes','blob')]:
            for row in pg.execute(f'SELECT {column} FROM {table} WHERE thread_id=%s', (cfg['configurable']['thread_id'],)):
                assert MARKER.encode() not in (row[column] if isinstance(row[column], bytes) else json.dumps(row[column], ensure_ascii=False).encode())
        assert list(new.list(cfg, filter={'private': MARKER}, limit=1)) == [restored]
    command.downgrade(migration_config, '0053')
    with seeded_db.connect() as conn:
        assert dict(conn.execute(text('SELECT id,check_result IS NULL FROM cards WHERE id=ANY(:ids)'), {'ids':nullable}).all()) == nulls
        for (table, column), values in before.items():
            assert list(conn.scalars(text(f'SELECT {column} FROM {table} ORDER BY {column}::text'))) == values
    with connection(seeded_db) as pg:
        old = PostgresSaver(pg, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
        assert old.get_tuple(saved) == before_cp
    command.upgrade(migration_config, '0054')


def test_strict_saver_handles_new_graph_interrupt_and_resume(seeded_db, alembic_config):
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import Command, interrupt
    from typing import TypedDict
    class State(TypedDict):
        text: str
        stable: str
    def wait(state):
        approved = interrupt({'text': state['text']})
        return {'text': approved}
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    with connection(seeded_db) as pg:
        old = PostgresSaver(pg,serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
        old.setup()
    command.downgrade(alembic_config,'0053')
    with connection(seeded_db) as pg:
        old = PostgresSaver(pg,serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
        builder = StateGraph(State)
        builder.add_node('wait', wait)
        builder.add_edge(START, 'wait')
        builder.add_edge('wait', END)
        graph = builder.compile(checkpointer=old)
        cfg = {'configurable': {'thread_id': str(uuid4())}}
        graph.invoke({'text': MARKER, 'stable': '[TEST] 바뀌지 않은 ID'}, cfg)
    command.upgrade(alembic_config,'0054')
    with connection(seeded_db) as pg:
        saver = PiiPostgresSaver(pg)
        graph = builder.compile(checkpointer=saver)
        assert graph.get_state(cfg).values == {'text': MARKER, 'stable': '[TEST] 바뀌지 않은 ID'}
        assert graph.invoke(Command(resume=MARKER+'-승인'), cfg)['text'] == MARKER+'-승인'
        assert graph.get_state(cfg).next == ()
        assert graph.get_state(cfg).values == {'text': MARKER+'-승인', 'stable': '[TEST] 바뀌지 않은 ID'}
        for table, column in [('checkpoints','checkpoint'), ('checkpoints','metadata'), ('checkpoint_blobs','blob'), ('checkpoint_writes','blob')]:
            for row in pg.execute(f'SELECT {column} FROM {table} WHERE thread_id=%s', (cfg['configurable']['thread_id'],)):
                value = row[column]
                raw = value if isinstance(value, bytes) else json.dumps(value,ensure_ascii=False).encode()
                assert MARKER.encode() not in raw
                assert '[TEST] 바뀌지 않은 ID'.encode() not in raw
                if isinstance(value, bytes):
                    assert value.startswith(b'YCE1')


def test_0054_missing_keys_rolls_back_even_empty_database(db_engine, alembic_config, monkeypatch):
    command.upgrade(alembic_config, 'head')
    command.downgrade(alembic_config, '0053')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    try:
        with monkeypatch.context() as patch:
            for name in ('PII_KEYS','PII_ACTIVE_KEY','PII_INDEX_KEY'):
                patch.delenv(name, raising=False)
            reset_keyring()
            with pytest.raises(RuntimeError, match='PII_KEYS'):
                command.upgrade(alembic_config, '0054')
        with db_engine.connect() as conn:
            assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0053'
            assert not conn.scalar(text("SELECT EXISTS(SELECT FROM information_schema.columns WHERE table_name='event_checks' AND column_name='event_key_index')"))
    finally:
        reset_keyring()
        keyring()
        command.upgrade(alembic_config, 'head')


def test_corrupt_json_downgrade_rolls_back_previous_columns(seeded_db, alembic_config):
    with seeded_db.begin() as conn:
        key = conn.scalar(text("""INSERT INTO cards(org_id,request_id,kind,status,assignee_id,due_at)
            SELECT org_id,id,'reply_draft','pending',:teacher,now() FROM requests LIMIT 1 RETURNING id"""), {'teacher':seed.TEACHER})
        conn.execute(pii_json('UPDATE requests SET care_detail=CAST(:value AS jsonb)', writes={'value':'requests.care_detail'}), {'value':{'medication_name':MARKER}})
        original = conn.scalar(text('SELECT draft FROM cards WHERE id=:id'), {'id':key})
        before = conn.scalar(text('SELECT care_detail FROM requests LIMIT 1'))
        conn.execute(text("UPDATE cards SET draft=CAST(:value AS jsonb) WHERE id=:id"), {'id':key,'value':json.dumps({'text':MARKER})})
    try:
        with pytest.raises(ValueError,match='암호화되지'):
            command.downgrade(alembic_config,'0053')
        with seeded_db.connect() as conn:
            assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0056'
            assert conn.scalar(text('SELECT care_detail FROM requests LIMIT 1')) == before
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text('UPDATE cards SET draft=CAST(:value AS jsonb) WHERE id=:id'), {'id':key,'value':json.dumps(original)})


@pytest.mark.parametrize('value,subset', [
    ({'outer':{'a':1,'b':2}}, {'outer':{'a':1}}),
    ({'items':[1,2,{'a':2,'b':3}]}, {'items':[{'a':2}]}),
    ({'items':[1,2]}, {'items':1}),
    ({'items':[[1,2]]}, {'items':[1]}),
    ({'active':True}, {'active':1}),
    ({'n':1.0}, {'n':1}),
    ({'a':None}, {'missing':None}),
    ({'items':[1]}, {'items':[1,1]}),
])
def test_checkpoint_metadata_filter_matches_postgresql(db_engine, value, subset):
    from app.core.pii_checkpoints import _contains
    with db_engine.connect() as conn:
        expected = conn.scalar(text('SELECT CAST(:value AS jsonb) @> CAST(:subset AS jsonb)'),
                               {'value':json.dumps(value), 'subset':json.dumps(subset)})
    assert _contains(value,subset) is expected
