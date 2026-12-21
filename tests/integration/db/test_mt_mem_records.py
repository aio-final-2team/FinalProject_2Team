"""[TEST] 기억 행동에서 본문 없는 기록까지 실제 DB로 확인한다."""
import json
import logging
from dataclasses import replace

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json, event_query
from app.core.pii_fields import pii_text

from app.core import ai_runs, config, jobs, users
from app.mock import seed
from app.modules.memories import memories
from tests.integration.db.test_a_reply import start

PRIVATE = '[TEST] 원문비밀은새기록에넣지않아요'


def memory(conn, kind='care_note', status='confirmed', days=0):
    return conn.scalar(pii_text('INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status,created_at)\n        VALUES (:org,:owner,:child,:kind,:body,:status,now()-make_interval(days=>:days)) RETURNING id', writes={"body": "memories.content"}),
        dict(org=seed.ORG, owner=seed.PARENT if kind!='tone' else seed.TEACHER,
             child=seed.CHILD if kind=='care_note' else None, kind=kind, body=PRIVATE, status=status, days=days))


@pytest.mark.parametrize('level', ['basic', 'debug'])
def test_readers_attach_only_selected_ids(seeded_db, monkeypatch, level, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(config, 'settings', replace(config.settings, log_detail=level))
    with seeded_db.begin() as c:
        tone = memory(c, 'tone')
        pref = memory(c, 'preference')
        care = memory(c)
        memory(c, status='pending')
        rule = c.scalar(pii_text("INSERT INTO memory_rules(org_id,owner_id,reason_code,rule_text,rule_json,status)\n            VALUES (:org,:owner,'other',:body,'{}','active') RETURNING id", writes={"body": "memory_rules.rule_text"}),
            dict(org=seed.ORG, owner=seed.TEACHER, body=PRIVATE))
    with ai_runs.ai_run('reply', 'writer', org_id=seed.ORG, target_type='request', target_id='test'):
        with seeded_db.begin() as c:
            assert memories.load_tones(c, seed.ORG, seed.TEACHER) == [dict(kind='tone', content=PRIVATE)]
            memories.load_preferences(c, seed.ORG, seed.PARENT)
            memories.load_child_notes(c, seed.ORG, seed.CHILD, seed.PARENT)
            memories.active_rules(c, seed.ORG, seed.TEACHER)
        ai_runs.record(model='fake', output_text=PRIVATE)
    with seeded_db.connect() as c:
        row = c.execute(text('SELECT * FROM ai_runs')).mappings().one()
    assert set(row.memory_ids) == {tone, pref, care}
    assert row.rule_ids == [str(rule)]
    assert 'tone_count=1' in caplog.text and 'category_code=general' in caplog.text
    assert PRIVATE not in str(dict(row)) + caplog.text


@pytest.mark.parametrize('operation,reason', [('delete','manual'), ('discard','manual'), ('expire','expired')])
def test_removal_records_kind_age_and_reason(seeded_db, operation, reason):
    with seeded_db.begin() as c:
        mid = memory(c, status='confirmed' if operation=='delete' else 'pending', days=15)
    parent = users.get_user(seed.PARENT)
    if operation == 'delete':
        memories.delete(parent, mid)
    elif operation == 'discard':
        memories.confirm(parent, mid, 'discard')
    else:
        assert memories.expire_care_candidates() == 1
        assert memories.expire_care_candidates() == 0
    with seeded_db.connect() as c:
        events = c.execute(event_query("SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,actor_id FROM events WHERE action='memory_deleted'")).all()
        assert len(events) == 1
        action, detail, actor = events[0]
        assert detail['kind'] == 'care_note' and detail['reason_code'] == reason and detail['age_days'] >= 15
        assert detail['deleted_at'] and set(detail) <= {'trace_id','kind','reason_code','age_days','deleted_at'}
        assert actor == (None if operation=='expire' else seed.PARENT)
        assert c.scalar(pii_text('SELECT content FROM memories WHERE id=:id', reads=("memories.content",)), dict(id=mid)) == ''
        assert PRIVATE not in str(events)


def test_api_only_maintenance_expires_care(seeded_db, monkeypatch):
    from app.modules.requests import runner, requests, care_read
    from app.modules.photos import class_photos
    from app.core import consultation_notes, log_policy
    from app.maintenance import purge_withdrawn
    for obj, name in [(runner,'sweep_missing_cards'),(requests,'sweep_expired_requests'),
                      (care_read,'sweep_unread_care'),(class_photos,'pending'),
                      (consultation_notes,'expire_unconfirmed'),(log_policy,'purge_expired'),(purge_withdrawn,'purge_due')]:
        monkeypatch.setattr(obj, name, lambda *a: [])
    with seeded_db.begin() as c:
        memory(c, status='pending', days=15)
    jobs.run_api_maintenance()
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM memories WHERE confirm_status='pending'")) == 0
        assert PRIVATE not in str(c.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events")).all())


def test_failure_has_specific_code(seeded_db):
    with seeded_db.begin() as c:
        rid = start(c)
        req = dict(c.execute(pii_json('SELECT * FROM requests WHERE id=:id', reads=('requests.title', 'requests.body', 'requests.care_detail')), dict(id=rid)).mappings().one())
    memories.memory_failed(None, 'extract_parent', req)
    with seeded_db.connect() as c:
        detail = c.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='tool_failed'"))
    assert detail['code'] == 'SAVE_FAILED' and detail['failure_kind'] == 'MEMORY_EXTRACTION_FAILED'
    assert PRIVATE not in json.dumps(detail)


@pytest.mark.parametrize('design', ['legacy','a'])
def test_actual_note_draft_transfers_used_ids_to_writer_thread(db_client, seeded_db, monkeypatch, design):
    from app.core.auth import issue_token
    from app.modules.daily_notes import stub_writer
    from tests.integration.db.test_daily_notes_runner import draft, set_writer
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design=design))
    with seeded_db.begin() as c:
        tone, care = memory(c, 'tone'), memory(c)
    def writer(payload):
        ai_runs.record(model='fake', output_text=PRIVATE)
        return stub_writer.write(payload)
    set_writer(monkeypatch, writer)
    headers = dict(Authorization='Bearer '+issue_token(users.get_user(seed.TEACHER)))
    response = draft(db_client, headers)
    assert response.status_code == 202, response.text
    with seeded_db.connect() as c:
        row = c.execute(text("SELECT * FROM ai_runs WHERE model='fake'")).mappings().one()
        assert set(row.memory_ids) == {tone, care}
        assert row.feature=='daily_note' and row.target_type=='daily_note_input'
        assert row.target_id==response.json()['input_id']
        assert PRIVATE not in str(dict(row))


@pytest.mark.parametrize('error,code', [(ValueError(PRIVATE),'MEMORY_VALIDATION_FAILED'),
                                      (TimeoutError(PRIVATE),'MEMORY_TIMEOUT'),
                                      (RuntimeError(PRIVATE),'MEMORY_SAVE_FAILED')])
def test_failure_kind_never_keeps_error_text(seeded_db, error, code):
    with seeded_db.begin() as c:
        rid = start(c)
        req = dict(c.execute(pii_json('SELECT * FROM requests WHERE id=:id', reads=('requests.title', 'requests.body', 'requests.care_detail')), dict(id=rid)).mappings().one())
    memories.memory_failed(None, 'save_answer', req, error)
    with seeded_db.connect() as c:
        detail = c.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='tool_failed'"))
    assert detail['code']=='SAVE_FAILED' and detail['failure_kind']==code and PRIVATE not in str(detail)


def test_tone_limit_also_records_deletion_without_erasing_original(seeded_db):
    from app.core.constants import TONE_LIMIT
    with seeded_db.begin() as c:
        ids = [memory(c, 'tone') for _ in range(TONE_LIMIT+1)]
        memories.save_tones(c, users.get_user(seed.TEACHER), dict(id=None,version=1), [], [])
        detail = c.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='memory_deleted'"))
        assert detail['kind']=='tone' and detail['reason_code']=='tone_limit'
        assert c.scalar(pii_text('SELECT content FROM memories WHERE id=:id', reads=("memories.content",)), dict(id=ids[0])) == PRIVATE
        assert PRIVATE not in str(detail)


def test_logging_failure_does_not_change_memory_reads(seeded_db, monkeypatch, caplog):
    from app.modules.memories import records
    with seeded_db.begin() as c:
        memory(c, 'tone')
        memory(c)
    monkeypatch.setattr(records, 'note_used', lambda *a,**k: (_ for _ in ()).throw(RuntimeError(PRIVATE)))
    with seeded_db.begin() as c:
        assert memories.load_tones(c, seed.ORG, seed.TEACHER) == [dict(kind='tone',content=PRIVATE)]
        assert memories.load_child_notes(c, seed.ORG, seed.CHILD, seed.PARENT) == [dict(kind='care_note',content=PRIVATE)]
    assert 'RuntimeError' in caplog.text and PRIVATE not in caplog.text


def test_writer_and_checker_contexts_preserve_selected_ids(seeded_db):
    from app.modules.memories.records import observed_model
    class Model:
        def __init__(self, role):
            self.role=role
        def json(self, system, user):
            ai_runs.record(model='fake', output_text=PRIVATE)
            return {}
    with ai_runs.ai_run('reply','writer',org_id=seed.ORG,target_id='test',target_type='request'):
        ai_runs.note_used([5])
        for role in ('DOCUMENT','CHECKER'):
            observed_model(Model(role)).json('', '{}')
    with seeded_db.connect() as c:
        rows = c.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()
    assert [(r.role,r.memory_ids) for r in rows] == [('writer',[5]),('checker',[5])]
    assert PRIVATE not in str([dict(r) for r in rows])


def test_real_note_graph_records_only_each_childs_selected_sources(db_client, seeded_db, monkeypatch):
    from agents.graphs import daily_note
    from app.core.auth import issue_token
    from tests.integration.db.test_daily_notes_runner import draft, set_writer
    with seeded_db.begin() as c:
        tone = memory(c, 'tone')
        children = c.scalars(text('SELECT id FROM children WHERE classroom_id=:room ORDER BY id'), dict(room=seed.CLASS_STAR)).all()
        care = {child:c.scalar(pii_text("INSERT INTO memories(org_id,owner_id,child_id,kind,content)\n            VALUES (:org,:owner,:child,'care_note',:body) RETURNING id", writes={"body": "memories.content"}),
            dict(org=seed.ORG,owner=seed.PARENT,child=child,body=PRIVATE)) for child in children}
    class Model:
        def json(self, system, user):
            if 'draft' in json.loads(user):
                return dict(passed=True,issues=[])
            ai_runs.record(model='per-child', output_text=PRIVATE)
            return dict(child='[TEST] 블록을 쌓았어요.',requests=[])
    set_writer(monkeypatch, lambda payload: daily_note.draft_daily_notes(payload,writer=Model(),checker=Model()))
    headers = dict(Authorization='Bearer '+issue_token(users.get_user(seed.TEACHER)))
    result = draft(db_client,headers,child_memos=[dict(child_id=str(child),memo='[TEST] 블록을 쌓았어요.') for child in children])
    assert result.status_code == 202, result.text
    with seeded_db.connect() as c:
        rows = c.execute(text("SELECT * FROM ai_runs WHERE model='per-child'")).mappings().all()
    assert set(row.child_id for row in rows)==set(children)
    assert all(set(row.memory_ids)=={tone,care[row.child_id]} for row in rows)
    assert PRIVATE not in str([dict(r) for r in rows])
