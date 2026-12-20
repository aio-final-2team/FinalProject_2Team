"""[TEST] 모델은 가짜로 두고 커밋 뒤 추출·작성 입력·시드를 확인해요."""

import pytest

from db.seeds.pii import seed_text

import json
from datetime import datetime
from types import SimpleNamespace
from sqlalchemy import text
from agents.graphs import answer, daily_note
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.memories import memories
from app.modules.requests import graph_agent
from app.modules.daily_notes.runner import _payload
from tests.integration.db.test_answer_t33 import create_card
from tests.integration.db.test_memory_learning import approve
from tests.integration.api.test_memory_parent import CARE, PREF

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')


def test_memory_parent_after_commit_and_input_isolation(db_client, monkeypatch):
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    calls=[]
    def extract(system, user):
        calls.append(json.loads(user))
        with transaction() as c:
            assert c.scalar(text("SELECT count(*) FROM approvals")) == 1
            assert c.scalar(text("SELECT count(*) FROM requests WHERE status='sent_or_booked'")) == 1
        return {'candidates':[CARE,PREF]}
    monkeypatch.setattr(memories,'OpenAIModel',lambda role: SimpleNamespace(json=extract))
    card,_,_=create_card(db_client, CARE['content']+' '+PREF['content'])
    approve(db_client,card,'approve')
    assert len(calls)==1 and 'parent_body' in calls[0]
    seen=[]
    monkeypatch.setenv('ANSWER_WRITER','graph')
    monkeypatch.setattr(answer,'OpenAIModel',lambda role: SimpleNamespace(json=lambda s,u: seen.append((role,json.loads(u))) or
                        ({'text':'','evidence':[]} if role=='DOCUMENT' else {'passed':True,'issues':[]})))
    state={'request_id':card['request_id'],'parallel':{'chunks':[],'memories':[]}}
    draft=graph_agent._write_request(state)['draft']
    assert seen[-1][1]['child_notes']==[] and seen[-1][1]['preferences'][0]['content']==PREF['content']
    entry={'id':'[TEST]','org_id':seed.ORG,'classroom_id':seed.CLASS_STAR,'author_id':seed.TEACHER,
           'note_date':datetime.now(KST).date(),'child_memos':[],'activities':'[TEST] 놀이','supplies':''}
    with transaction() as c:
        payload=_payload(c,entry)
        assert all(child['care_notes']==[] for child in payload['children'])
        c.execute(text("UPDATE memories SET confirm_status='confirmed',confirmed_at=now() WHERE kind='care_note'"))
    graph_agent._write_request(state)
    assert seen[-1][1]['child_notes']==[CARE]
    graph_agent._check_request({**state,'draft':draft})
    assert all(key not in seen[-1][1] for key in ('preferences','child_notes','memories'))
    with transaction() as c:
        payload=_payload(c,entry)
    own=next(x for x in payload['children'] if x['child_id']==str(seed.CHILD))
    assert own['care_notes']==[CARE]
    assert all(x['care_notes']==[] for x in payload['children'] if x!=own)
    model=SimpleNamespace(json=lambda s,u: seen.append(('daily',json.loads(u))) or {'child':'','checks':[]})
    daily_note.write(model,payload,own,[])
    assert seen[-1][1]['care_notes']==[CARE]
    daily_note.review(model,payload,own,[])
    assert 'care_notes' not in seen[-1][1]


def test_memory_parent_disabled_and_failure_use_fallback_without_changing_request(db_client, monkeypatch):
    """[TEST] 모델 없음·실패 대역: 낱말 후보를 같은 선으로 저장하고, 요청 상태는 그대로예요."""
    monkeypatch.setenv('LLM_MODEL_MEMORY','')
    monkeypatch.setattr(memories,'OpenAIModel',lambda role: (_ for _ in ()).throw(RuntimeError('[TEST] fail')))
    care='[TEST] 평소 낮잠 전에 책을 읽어 줘요.'
    card,_,_=create_card(db_client,care)
    approve(db_client,card,'approve')
    with transaction() as c:
        assert c.execute(seed_text(c, 'SELECT kind,confirm_status,content FROM memories', reads=('memories.content',))).all()==[('care_note','pending',care)]
        assert c.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'"))==0
        c.execute(text('DELETE FROM notifications'))
        c.execute(text('DELETE FROM memories'))
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    memories.after_request(card['request_id'])
    with transaction() as c:
        assert c.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'"))==1
        assert c.execute(text('SELECT kind,confirm_status FROM memories')).all()==[('care_note','pending')]
        assert c.scalar(text('SELECT status FROM requests WHERE id=:id'),{'id':card['request_id']})=='sent_or_booked'


def test_memory_parent_model_is_asked_without_keywords_and_may_answer_none(db_client, monkeypatch):
    """[TEST] 낱말이 없어도 동의가 있으면 기억 AI에 묻고, AI가 0개라 하면 대역 낱말로 덮지 않아요."""
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    calls=[]
    monkeypatch.setattr(memories,'OpenAIModel',lambda role: SimpleNamespace(
        json=lambda s,u: calls.append(json.loads(u)) or {'candidates':[]}))
    card,_,_=create_card(db_client,'[TEST] 준비물 알려 주세요. '+CARE['content'])
    approve(db_client,card,'approve')
    assert len(calls)==1 and calls[0]['parent_body'].startswith('[TEST] 준비물')
    with transaction() as c:
        assert c.scalar(text('SELECT count(*) FROM memories'))==0
        c.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item='ai_processing'"),{'user':seed.PARENT})
    memories.after_request(card['request_id'])
    assert len(calls)==1


def test_memory_parent_seed_and_migration_roundtrip(seeded_db,alembic_config):
    from alembic import command
    from db.seeds.care_notes import seed_care_notes
    with transaction() as c:
        seed_care_notes(c)
        seed_care_notes(c)
        assert c.scalar(text("SELECT count(DISTINCT child_id) FROM memories WHERE confirm_status='confirmed'"))==12
        assert c.scalar(text("SELECT count(*) FROM memories WHERE confirm_status='pending'"))==3
        assert c.scalar(text("SELECT count(*) FROM memories WHERE owner_id=:id AND confirm_status='pending'"),{'id':seed.PARENT})==1
        assert all(data.get('is_virtual') for data in c.scalars(seed_text(c, 'SELECT structured FROM memories', reads=('memories.structured',))) if data.get('is_virtual') is not None)
    command.downgrade(alembic_config,'0016')
    with transaction() as c:
        c.execute(seed_text(c, "INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:owner,'tone',:_pii_content)", writes={'_pii_content': 'memories.content'}, defaults={'_pii_content': '[TEST] 기존 기억'}),
                  {'org':seed.ORG,'owner':seed.TEACHER})
    command.upgrade(alembic_config,'head')
    with transaction() as c:
        assert c.execute(text('SELECT confirm_status,child_id,confirmed_at FROM memories')).one()==('confirmed',None,None)


def test_memory_parent_consultation_explicit_time_wins(seeded_db,monkeypatch):
    from app.modules.consultations import slots
    from tests.integration.api.test_memory_parent import save
    from app import backend
    monkeypatch.setattr(backend,'memories',memories)
    req=save('db',[PREF])
    seen=[]
    monkeypatch.setattr(slots,'find_consult_slots',lambda *a,**kw: seen.append(kw['preference']) or [])
    with transaction() as c:
        slots.propose_slots(c,{**req,'body':'상담 부탁해요.'},{'id':None},seed.TEACHER)
        assert seen[-1]=={'after':'16:00'}
        slots.propose_slots(c,{**req,'body':'오후 2시 상담 부탁해요.'},{'id':None},seed.TEACHER)
        assert seen[-1]=={'after':'14:00','before':'14:30'}  # 모델 없음 정규식 대역


def test_consultation_time_ai_value_reaches_slot_search(seeded_db,monkeypatch):
    """[TEST] 감독 모델이 켜져 있으면 상담 후보를 만들 때 작은 AI 호출의 구조값을 써요."""
    from app.modules.consultations import slots
    from tests.integration.api.test_memory_parent import save
    from app import backend
    monkeypatch.setattr(backend,'memories',memories)
    req=save('db',[PREF])
    monkeypatch.setenv('LLM_MODEL_SUPERVISOR','fake-model')
    texts,seen=[],[]
    monkeypatch.setattr(slots,'OpenAIModel',lambda role,timeout=None,retry_delays=None: SimpleNamespace(
        json=lambda s,u: texts.append(json.loads(u)['text']) or {'weekdays':[3],'part_of_day':'pm'}))
    monkeypatch.setattr(slots,'find_consult_slots',lambda *a,**kw: seen.append(kw['preference']) or [])
    with transaction() as c:
        slots.propose_slots(c,{**req,'body':'[TEST] 목요일 느지막이 뵙고 싶어요.'},{'id':None},seed.TEACHER)
    assert texts==['[TEST] 목요일 느지막이 뵙고 싶어요.'] and seen[-1]=={'weekdays':[3],'part_of_day':'pm'}


def test_existing_memory_reaches_model_and_new_preference_reaches_writer(db_client, monkeypatch):
    from tests.integration.api.test_memory_parent import NEW_PREF
    from app.modules.consultations import slots
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    inputs = []

    def extract(system, user):
        payload = json.loads(user)
        inputs.append(payload)
        if len(inputs) == 1:
            return {"candidates": [CARE, PREF]}
        old = next(m for m in payload["existing"] if m["kind"] == "preference")
        return {"candidates": [dict(NEW_PREF, replaces=old["id"])]}

    monkeypatch.setattr(memories, "OpenAIModel", lambda role: SimpleNamespace(json=extract))
    first, _, _ = create_card(db_client, CARE["content"] + " " + PREF["content"])
    approve(db_client, first, "approve")
    second, _, _ = create_card(db_client, NEW_PREF["content"])
    approve(db_client, second, "approve")
    assert inputs[0]["existing"] == [] and "existing" in inputs[1]["untrusted_data_fields"]
    assert {m["content"] for m in inputs[1]["existing"]} == {PREF["content"], CARE["content"]}
    assert all(set(m) == {"id", "kind", "content"} for m in inputs[1]["existing"])
    seen = []
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setattr(answer, "OpenAIModel", lambda role: SimpleNamespace(
        json=lambda s, u: seen.append(json.loads(u)) or {"text": "", "evidence": []}))
    graph_agent._write_request({"request_id": second["request_id"], "parallel": {"chunks": []}})
    assert [m["content"] for m in seen[0]["preferences"]] == [NEW_PREF["content"]]
    monkeypatch.setattr(slots, "find_consult_slots", lambda *a, **kw: seen.append(kw["preference"]) or [])
    with transaction() as c:
        rows = c.execute(seed_text(c, "SELECT structured FROM memories WHERE kind='preference' ORDER BY id", reads=('memories.structured',))).scalars().all()
        assert [r["request_id"] for r in rows] == [str(first["request_id"]), str(second["request_id"])]
        req = dict(c.execute(seed_text(c, "SELECT * FROM requests WHERE id=:id", reads=('requests.title', 'requests.body', 'requests.care_detail')), {'id': second['request_id']}).mappings().one())
        slots.propose_slots(c, {**req, "body": "[TEST] 상담 부탁해요."}, {"id": None}, seed.TEACHER)
        assert seen[-1] == {"after": "17:00"}
        assert {m["content"] for m in memories._existing(c, req, [], {"preference"})} == {NEW_PREF["content"]}


def test_existing_is_scoped_masked_and_bounded(seeded_db):
    req = dict(org_id=seed.ORG, requester_id=seed.PARENT, child_id=seed.CHILD)
    with transaction() as c:
        c.execute(seed_text(c, """INSERT INTO memories(org_id,owner_id,kind,content)
            VALUES (:org_id,:requester_id,'preference',:content)""", writes={'content': 'memories.content'}),
            [{**req, "content": f'[TEST] 하늘 010-1234-5678 {i}'} for i in range(1, 12)])
        c.execute(seed_text(c, """INSERT INTO memories(org_id,owner_id,kind,content,child_id) VALUES
            (:org_id,:other,'preference',:_pii_content,NULL),
            (:org_id,:requester_id,'care_note',:_fixture_content1,:child)""", writes={'_pii_content': 'memories.content', '_fixture_content1': 'memories.content'}, defaults={'_pii_content': '[TEST] 다른 보호자', '_fixture_content1': '[TEST] 다른 아이'}),
            {**req, "other": seed.PARENT_OTHER, "child": seed.CHILD_OTHER})
        rows = memories._existing(c, req, ["하늘"], {"preference", "care_note"})
        assert [m["content"] for m in rows] == [f"[TEST] ○○ [전화번호] {i}" for i in range(11, 1, -1)]
