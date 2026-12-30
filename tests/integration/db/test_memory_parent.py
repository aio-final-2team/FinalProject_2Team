"""[TEST] 모델은 가짜로 두고 커밋 뒤 추출·작성 입력·시드를 확인해요."""
import json
from datetime import datetime
from types import SimpleNamespace
from sqlalchemy import text
from agents.graphs import daily_note
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.memories import memories
from app.modules.requests import graph_agent
from app.modules.daily_notes.runner import _payload
from tests.integration.db.test_answer_t33 import create_card
from tests.integration.db.test_memory_learning import approve
from tests.integration.api.test_memory_parent import CARE, PREF


def test_memory_parent_after_commit_and_input_isolation(db_client, monkeypatch, ai_draft):
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    calls=[]
    def extract(system, user):
        calls.append(json.loads(user))
        with transaction() as c:
            assert c.scalar(text("SELECT count(*) FROM approvals")) == 1
            assert c.scalar(text("SELECT count(*) FROM requests WHERE status='sent_or_booked'")) == 1
        return {"candidates": [dict(CARE, structured=dict(category="알레르기", items=["견과류"])), PREF]}
    monkeypatch.setattr("agents.ask.OpenAIModel",lambda role: SimpleNamespace(json=extract))
    card,_,_=create_card(db_client, CARE['content']+' '+PREF['content'])
    approve(db_client,card,'approve')
    assert len(calls)==1 and 'parent_body' in calls[0]
    seen=[]
    monkeypatch.setenv('ANSWER_WRITER','graph')
    monkeypatch.setattr("agents.ask.OpenAIModel",lambda role: SimpleNamespace(json=lambda s,u: seen.append((role,json.loads(u))) or
                        ({'text':'','evidence':[]} if role=='DOCUMENT' else {'passed':True,'issues':[]})))
    state={'request_id':card['request_id'],'parallel':{'chunks':[],'memories':[]}}
    draft=graph_agent._write_request(state)['draft']
    assert seen[-1][1]['preferences'][0]['content']==PREF['content']
    entry={'id':'[TEST]','org_id':seed.ORG,'classroom_id':seed.CLASS_STAR,'author_id':seed.TEACHER,
           'note_date':datetime.now(KST).date(),'child_memos':[],'activities':'[TEST] 놀이','supplies':''}
    with transaction() as c:
        payload=_payload(c,entry)
        c.execute(text("UPDATE memories SET confirm_status='confirmed',confirmed_at=now() WHERE kind='care_note'"))
    graph_agent._write_request(state)
    assert 'child_notes' not in seen[-1][1] and CARE['content'] not in json.dumps(
        {k:v for k,v in seen[-1][1].items() if k!='question'},ensure_ascii=False)
    graph_agent._check_request({**state,'draft':draft})
    assert all(key not in seen[-1][1] for key in ('preferences','child_notes','memories'))
    with transaction() as c:
        payload=_payload(c,entry)
    own=next(x for x in payload['children'] if x['child_id']==str(seed.CHILD))
    assert CARE['content'] not in json.dumps(payload,ensure_ascii=False)
    model=SimpleNamespace(json=lambda s,u: seen.append(('daily',json.loads(u))) or {'child':'','checks':[]})
    daily_note.write(model,payload,own,[])
    daily_note.review(model,payload,own,[])
    assert all('care_notes' not in sent and CARE['content'] not in str(sent) for _,sent in seen[-2:])


def test_memory_parent_disabled_and_failure_use_fallback_without_changing_request(db_client, monkeypatch, ai_draft):
    """[TEST] 모델 없음·실패 대역: 낱말 후보를 같은 선으로 저장하고, 요청 상태는 그대로예요."""
    monkeypatch.setenv('LLM_MODEL_MEMORY','')
    monkeypatch.setattr("agents.ask.OpenAIModel",lambda role: (_ for _ in ()).throw(RuntimeError('[TEST] fail')))
    care='[TEST] 평소 낮잠 전에 책을 읽어 줘요.'
    card,_,_=create_card(db_client,care)
    approve(db_client,card,'approve')
    with transaction() as c:
        assert c.execute(text('SELECT kind,confirm_status,content FROM memories')).all()==[('care_note','pending',care)]
        assert c.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'"))==0
        c.execute(text('DELETE FROM notifications'))
        c.execute(text('DELETE FROM memories'))
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    memories.after_request(card['request_id'])
    with transaction() as c:
        assert c.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'"))==1
        assert c.execute(text('SELECT kind,confirm_status FROM memories')).all()==[('care_note','pending')]
        assert c.scalar(text('SELECT status FROM requests WHERE id=:id'),{'id':card['request_id']})=='sent_or_booked'


def test_memory_parent_model_is_asked_without_keywords_and_may_answer_none(db_client, monkeypatch, ai_draft):
    """[TEST] 낱말이 없어도 동의가 있으면 기억 AI에 묻고, AI가 0개라 하면 대역 낱말로 덮지 않아요."""
    monkeypatch.setenv('LLM_MODEL_MEMORY','fake-memory')
    calls=[]
    monkeypatch.setattr("agents.ask.OpenAIModel",lambda role: SimpleNamespace(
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
        assert c.scalar(text("SELECT count(DISTINCT child_id) FROM memories WHERE confirm_status='confirmed'"))==30
        assert c.scalar(text("SELECT count(*) FROM memories WHERE confirm_status='pending'"))==3
        assert c.scalar(text("SELECT count(*) FROM memories WHERE owner_id=:id AND confirm_status='pending'"),{'id':seed.PARENT})==1
        assert c.scalar(text("SELECT bool_and((structured->>'is_virtual')::bool) FROM memories"))
    command.downgrade(alembic_config,'0016')
    with transaction() as c:
        c.execute(text("INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:owner,'tone','[TEST] 기존 기억')"),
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
    monkeypatch.setattr("agents.ask.OpenAIModel",lambda role,timeout=None,retry_delays=None: SimpleNamespace(
        json=lambda s,u: texts.append(json.loads(u)['text']) or {'weekdays':[3],'part_of_day':'pm'}))
    monkeypatch.setattr(slots,'find_consult_slots',lambda *a,**kw: seen.append(kw['preference']) or [])
    with transaction() as c:
        asked={**req,'body':'[TEST] 목요일 느지막이 뵙고 싶어요.'}
        body=slots.wish_text(c,asked)
    wish=slots.read_preference(body,datetime.now(KST))
    with transaction() as c:
        slots.propose_slots(c,asked,{'id':None},seed.TEACHER,explicit=wish)
    assert texts==['[TEST] 목요일 느지막이 뵙고 싶어요.'] and seen[-1]=={'weekdays':[3],'part_of_day':'pm'}


def test_existing_memory_reaches_model_and_new_preference_reaches_writer(db_client, monkeypatch, ai_draft):
    from tests.integration.api.test_memory_parent import NEW_PREF
    from app.modules.consultations import slots
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    inputs = []

    def extract(system, user):
        payload = json.loads(user)
        inputs.append(payload)
        if len(inputs) == 1:
            return {"candidates": [dict(CARE, structured=dict(category="알레르기", items=["견과류"])), PREF]}
        old = next(m for m in payload["existing"] if m["kind"] == "preference")
        return {"candidates": [dict(NEW_PREF, replaces=old["id"])]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=extract))
    first, _, _ = create_card(db_client, CARE["content"] + " " + PREF["content"])
    approve(db_client, first, "approve")
    second, _, _ = create_card(db_client, NEW_PREF["content"])
    approve(db_client, second, "approve")
    assert inputs[0]["existing"] == [] and "existing" in inputs[1]["untrusted_data_fields"]
    # 등록된 알레르기는 AI에 다시 보내지 않아요. 합치는 일은 보호자가 확인할 때 코드가 해요.
    assert {m["content"] for m in inputs[1]["existing"]} == {PREF["content"]}
    assert all(set(m) == {"id", "kind", "content"} for m in inputs[1]["existing"])
    seen = []
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(
        json=lambda s, u: seen.append(json.loads(u)) or {"text": "", "evidence": []}))
    graph_agent._write_request({"request_id": second["request_id"], "parallel": {"chunks": []}})
    assert [m["content"] for m in seen[0]["preferences"]] == [NEW_PREF["content"]]
    monkeypatch.setattr(slots, "find_consult_slots", lambda *a, **kw: seen.append(kw["preference"]) or [])
    with transaction() as c:
        rows = c.execute(text("SELECT structured FROM memories WHERE kind='preference' ORDER BY id")).scalars().all()
        assert [r["request_id"] for r in rows] == [str(first["request_id"]), str(second["request_id"])]
        req = dict(c.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": second["request_id"]}).mappings().one())
        slots.propose_slots(c, {**req, "body": "[TEST] 상담 부탁해요."}, {"id": None}, seed.TEACHER)
        assert seen[-1] == {"after": "17:00"}
        assert {m["content"] for m in memories._existing(c, req, [], {"preference"})} == {NEW_PREF["content"]}


def test_existing_is_scoped_masked_and_bounded(seeded_db):
    req = dict(org_id=seed.ORG, requester_id=seed.PARENT, child_id=seed.CHILD)
    with transaction() as c:
        c.execute(text("""INSERT INTO memories(org_id,owner_id,kind,content)
            SELECT :org_id,:requester_id,'preference','[TEST] 하늘 010-1234-5678 '||i FROM generate_series(1,11) i"""), req)
        c.execute(text("""INSERT INTO memories(org_id,owner_id,kind,content,child_id) VALUES
            (:org_id,:other,'preference','[TEST] 다른 보호자',NULL),
            (:org_id,:requester_id,'care_note','[TEST] 다른 아이',:child)"""),
            {**req, "other": seed.PARENT_OTHER, "child": seed.CHILD_OTHER})
        rows = memories._existing(c, req, ["하늘"], {"preference", "care_note"})
        assert [m["content"] for m in rows] == [f"[TEST] ○○ [전화번호] {i}" for i in range(11, 1, -1)]


def test_allergy_items_are_scoped_and_unknown_is_not_an_empty_list(seeded_db, monkeypatch):
    """[TEST] 예전 메모와 이번 메모 모두 현재 원·관계·확인을 거친 뒤에만 품목을 읽어요."""
    from app.maintenance.classify_care_notes import run
    from app.core.db import holding

    values = dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD)
    with transaction() as conn:
        def insert(body, data, status="confirmed"):
            return conn.scalar(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
                VALUES (:org,:owner,:child,'care_note',:body,CAST(:data AS jsonb),:status) RETURNING id"""),
                dict(values, body=body, data=json.dumps(data), status=status))
        old = insert("하늘이는 우유는 괜찮은데 치즈 먹으면 두드러기", {"request_id": "original"})
        unknown = insert("아직 품목 모름", {"category": "알레르기"})
        insert("호두 알레르기", {}, "pending")
        insert("땅콩 알레르기", {"category": "건강"})
        insert("밀 알레르기", {"category": "알레르기", "superseded_by": old})
        insert("그림 그리기", {"category": None, "category_checked": True})
        assert memories.load_allergy_items(conn, seed.ORG, seed.CHILD, seed.TEACHER_OTHER) == []
        assert memories.load_allergy_notes(conn, seed.ORG, seed.CHILD, seed.TEACHER) == ["아직 품목 모름"]
        assert memories.load_allergy_items(conn, seed.ORG, seed.CHILD, seed.PARENT) == [
            {"id": unknown, "items": None}, {"id": old, "items": None}]
    seen = []

    def classify(site, system, payload, about):
        assert not holding() and site == "돌봄 메모 분류" and "JSON" in system
        note = payload["care_note"]
        assert "하늘" not in note
        seen.append(note)
        return dict(category="알레르기", items=["치즈"] if "치즈" in note else None)

    monkeypatch.setattr(memories, "ask", classify)
    monkeypatch.setenv("LLM_MODEL_MEMORY", "test")
    assert run()["target"] == 2 and not seen
    assert run(apply=True) == dict(target=2, updated=1, unknown=1, skipped=0, failed=0)
    assert run(apply=True)["target"] == 1 and len(seen) == 3
    with transaction() as conn:
        assert memories.load_allergy_items(conn, seed.ORG, seed.CHILD, seed.TEACHER) == [
            {"id": unknown, "items": None}, {"id": old, "items": ["치즈"]}]
        assert conn.scalar(text("SELECT structured->>'request_id' FROM memories WHERE id=:id"), dict(id=old)) == "original"
        conn.execute(text("DELETE FROM user_consents WHERE user_id=:owner AND item='child_health'"), values)
    assert run(apply=True)["skipped"] == 1 and len(seen) == 3


def test_classification_does_not_revive_deleted_note(seeded_db, monkeypatch):
    """[TEST] 모델 응답을 기다리는 동안 버린 메모에 품목을 다시 채우지 않아요."""
    with transaction() as conn:
        mid = conn.scalar(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status)
            VALUES (:org,:owner,:child,'care_note','계란 못 먹어요','confirmed') RETURNING id"""),
            dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD))

    def discard(*args):
        with transaction() as conn:
            conn.execute(text("UPDATE memories SET deleted_at=now(),content='',structured='{}' WHERE id=:id"), dict(id=mid))
        return dict(category="알레르기", items=["계란"])

    monkeypatch.setattr(memories, "ask", discard)
    assert memories.complete_care_note(mid) == "skipped"
    with transaction() as conn:
        assert conn.scalar(text("SELECT structured FROM memories WHERE id=:id"), dict(id=mid)) == {}


def test_missing_kind_gets_only_one_note_and_preserves_unknown_on_failure(monkeypatch):
    body = "교실은 어디예요? 계란 못 먹어요"
    items = [dict(kind="care_note", content="계란 못 먹어요")]
    calls = []

    def ask(site, system, payload, about):
        assert site == "돌봄 메모 분류" and "JSON" in system
        calls.append(payload["care_note"])
        if len(calls) == 1:
            return dict(category="알레르기", items=["계란"])
        raise TimeoutError("[TEST]")

    monkeypatch.setattr(memories, "ask", ask)
    for expected in [dict(category="알레르기", items=["계란"]), {}]:
        result, = memories.prepare_parent(items, body, [], [], {"care_note"})
        assert result["structured"] == expected
    assert calls == ["계란 못 먹어요"] * 2
    assert not list(memories.prepare_parent(items, body, [], [], {"preference"}))
    assert len(calls) == 2


def test_guardian_confirm_completes_pending_note_without_db_lock(seeded_db, monkeypatch):
    from app.core import users
    from app.core.db import holding

    with transaction() as conn:
        mid = conn.scalar(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status)
            VALUES (:org,:owner,:child,'care_note','우유는 괜찮은데 치즈 먹으면 두드러기','pending') RETURNING id"""),
            dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD))
        assert memories.load_allergy_items(conn, seed.ORG, seed.CHILD, seed.TEACHER) == []

    def classify(*args):
        assert not holding()
        return dict(category="알레르기", items=["치즈"])

    monkeypatch.setenv("LLM_MODEL_MEMORY", "test")
    monkeypatch.setattr(memories, "ask", classify)
    assert memories.confirm(users.get_user(seed.PARENT), mid, "remember")["confirm_status"] == "confirmed"
    with transaction() as conn:
        assert memories.load_allergy_items(conn, seed.ORG, seed.CHILD, seed.TEACHER) == [{"id": mid, "items": ["치즈"]}]
