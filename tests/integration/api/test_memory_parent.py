"""[TEST] 보호자 기억의 확인 전 차단과 가정·반 경계를 확인해요."""
from uuid import uuid4
import pytest
from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api import test_memories, test_memory_learning
from tests.integration.api.test_memory_learning import find, change

# 다른 시험 파일의 fixture를 이름으로 묶어 둬요(import하면 ruff F811 오탐).
memory_backend = test_memories.memory_backend
saved_case = test_memory_learning.saved_case


def save(mode, candidates, body=None, **changes):
    req = dict(id=uuid4(), org_id=seed.ORG, requester_id=seed.PARENT, child_id=seed.CHILDREN[0]['id'],
               body=body or '견과류 알레르기가 있어요. 평소 상담은 오후 4시 이후를 선호해요.', **changes)
    # 알림의 요청 FK를 위해 실제 접수 대신 기본 시드 요청을 출처로 써요.
    req['id'] = seed.DEMO_NOTE_REQUESTS[0]['id']
    if mode == 'db':
        with transaction() as c:
            backend.memories.save_parent_candidates(c, req, candidates, [x['display_name'] for x in seed.CHILDREN])
    else:
        backend.memories.save_parent_candidates(req, candidates, [x['display_name'] for x in seed.CHILDREN])
    return req


def load(mode, child_id, reader_id):
    if mode == 'db':
        with transaction() as c:
            return backend.memories.load_child_notes(c, seed.ORG, child_id, reader_id)
    return backend.memories.load_child_notes(seed.ORG, child_id, reader_id)


CARE = dict(kind='care_note', content='견과류 알레르기가 있어요.')
PREF = dict(kind='preference', content='평소 상담은 오후 4시 이후를 선호해요.', structured={'after': '16:00'})


def test_memory_parent_pending_dedupe_and_preference(memory_backend):
    req = save(memory_backend, [CARE, PREF])
    save(memory_backend, [CARE, PREF])
    assert load(memory_backend, req['child_id'], seed.PARENT) == []
    if memory_backend == 'db':
        from sqlalchemy import text
        with transaction() as c:
            rows = c.execute(text("SELECT kind,confirm_status FROM memories")).all()
            assert sorted(rows) == [('care_note','pending'), ('preference','confirmed')]
            assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='memory_candidate'")) == 1
            assert backend.memories.load_preferences(c, seed.ORG, seed.PARENT)[0]['structured']['after'] == '16:00'
    else:
        assert len(store.state().memories) == 2
        assert len([n for n in store.state().notifications.values() if n.kind == 'memory_candidate']) == 1
        assert backend.memories.load_preferences(seed.ORG, seed.PARENT)[0]['structured']['after'] == '16:00'


def test_memory_parent_lines_block_diagnosis_sensitive_paraphrase_and_care_as_preference(memory_backend):
    """[TEST] AI가 고른 후보여도 진단·민감정보·원문 아님·돌봄을 선호로 돌린 것은 코드 선이 막아요.
    일회성·다른 아이 판단은 AI 몫이라, 낱말 대역은 tests/unit/test_memory_rules.py에서 따로 봐요."""
    from sqlalchemy import text
    for body, content in [('ADHD 진단으로 낮잠이 어려워요.','낮잠이 어려워요.'),
                          ('낮잠 연락은 010-1234-5678로 해요.','낮잠 연락은 010-1234-5678로 해요.'),
                          ('견과류 알레르기는 없어요.',CARE['content'])]:
        save(memory_backend, [dict(kind='care_note',content=content)],body)
    save(memory_backend, [dict(kind='preference',content='평소 견과류 알레르기가 있어요.')],
         '평소 견과류 알레르기가 있어요.')
    if memory_backend == 'db':
        with transaction() as c:
            assert c.scalar(text('SELECT count(*) FROM memories')) == 0
    else:
        assert not store.state().memories


def test_confirmed_care_category_precedes_five_recent_notes(client, parent, memory_backend):
    import json
    from unittest.mock import Mock
    from agents.graphs import daily_note

    req = save(memory_backend, [dict(CARE, structured={"category": "알레르기"})])
    pickup = dict(kind="care_note", content="[TEST] 귀가 때마다 보호자에게 연락해 주세요.")
    save(memory_backend, [dict(pickup, structured={"category": "귀가"})], pickup["content"])
    recent = [dict(kind="care_note", content=f"[TEST] 책 {i}권을 읽어 주세요.") for i in range(1, 7)]
    for item in recent:
        save(memory_backend, [item], item["content"])
    rows = client.get("/api/v1/memories?kind=care_note", headers=parent).json()["items"]
    assert next(m for m in rows if m["content"] == CARE["content"])["structured"]["category"] == "알레르기"
    assert load(memory_backend, req["child_id"], seed.TEACHER) == []
    for row in rows:
        path = f"/api/v1/memories/{row['id']}/confirm"
        assert client.post(path, headers=parent, json={"decision": "remember"}).status_code == 200

    child = {"display_name": "[TEST]", "care_notes": load(memory_backend, req["child_id"], seed.TEACHER)}
    model = Mock()
    model.json.return_value = {"child": ""}
    daily_note.write(model, {"note_date": "2026-12-16", "activities": "[TEST] 독서"}, child, [])
    assert json.loads(model.json.call_args.args[1])["care_notes"] == [
        dict(pickup, category="귀가"), dict(CARE, category="알레르기"), *reversed(recent[-5:])]


def test_memory_child_reader_scope_and_deleted(memory_backend):
    from sqlalchemy import text
    req = save(memory_backend, [CARE])
    if memory_backend == 'db':
        with transaction() as c:
            c.execute(text("UPDATE memories SET confirm_status='confirmed',confirmed_at=now()"))
    else:
        for m in store.state().memories.values():
            m.confirm_status = 'confirmed'
    assert load(memory_backend, req['child_id'], seed.PARENT)
    assert load(memory_backend, req['child_id'], seed.TEACHER)
    assert not load(memory_backend, req['child_id'], seed.TEACHER_OTHER)
    assert not load(memory_backend, req['child_id'], seed.DIRECTOR)
    assert not load(memory_backend, seed.CHILDREN[1]['id'], seed.PARENT)
    assert not load(memory_backend, req['child_id'], seed.PARENT_OTHER)
    if memory_backend == 'db':
        with transaction() as c:
            c.execute(text('UPDATE memories SET deleted_at=now()'))
    else:
        for m in store.state().memories.values():
            m.deleted_at=store.now()
    assert not load(memory_backend, req['child_id'], seed.TEACHER)


def test_memory_parent_get_scope_and_candidate_detail(client,parent,parent_other,teacher,director,memory_backend):
    req=save(memory_backend,[CARE,PREF])
    own=client.get('/api/v1/memories',headers=parent)
    assert own.status_code==200
    items=own.json()['items']
    assert {m['kind'] for m in items}=={'care_note','preference'}
    care=next(m for m in items if m['kind']=='care_note')
    assert care['child_name']==seed.CHILDREN[0]['display_name'] and care['confirm_status']=='pending'
    assert care['confirmed_at'] is None and care['title'] and care['source']=='memory'
    for headers in (parent_other,teacher,director):
        result=client.get('/api/v1/memories?kind=care_note',headers=headers)
        assert result.status_code==200 and result.json()['items']==[]
    detail=client.get(f"/api/v1/requests/{req['id']}",headers=parent)
    assert detail.status_code==200 and detail.json()['memory_candidates'][0]['id']==care['id']


def test_memory_parent_confirmation_discard_delete(client,parent,parent_other,teacher,memory_backend):
    req=save(memory_backend,[CARE])
    mid=client.get('/api/v1/memories?kind=care_note',headers=parent).json()['items'][0]['id']
    path=f'/api/v1/memories/{mid}/confirm'
    assert client.post(path,headers=parent_other,json={'decision':'remember'}).status_code==404
    assert client.post(path,headers=teacher,json={'decision':'remember'}).status_code==403
    confirmed=client.post(path,headers=parent,json={'decision':'remember'})
    assert confirmed.status_code==200 and confirmed.json()['confirmed_at']
    assert load(memory_backend,req['child_id'],seed.TEACHER)==[CARE]
    assert client.post(path,headers=parent,json={'decision':'discard'}).status_code==409
    assert client.delete(f'/api/v1/memories/{mid}',headers=parent).status_code==204
    assert not load(memory_backend,req['child_id'],seed.TEACHER)
    assert client.post(path,headers=parent,json={'decision':'remember'}).status_code==404
    save(memory_backend,[CARE])
    mid=client.get('/api/v1/memories?kind=care_note',headers=parent).json()['items'][0]['id']
    path=f'/api/v1/memories/{mid}/confirm'
    assert client.post(path,headers=parent,json={'decision':'discard'}).json()['confirm_status']=='discarded'
    row=client.get('/api/v1/memories?kind=care_note',headers=parent).json()['items'][0]
    assert row['content']=='' and row['structured']=={} and row['confirmed_at'] is None
    assert client.post(path,headers=parent,json={'decision':'remember'}).status_code==409
    assert not load(memory_backend,req['child_id'],seed.PARENT)


def test_memory_saved_answer_toggle_scope_and_invalidation(client,teacher,teacher_other,director,parent,saved_case):
    from tests.integration.api.helpers import decision
    assert decision(client,teacher,saved_case.cid).status_code==200
    listed=client.get('/api/v1/memories?kind=saved_answer',headers=teacher).json()
    assert len(listed['saved_answers'])==1 and listed['items'][0]['source']=='saved_answer'
    assert listed['items'][0]['kind']=='saved_answer'
    path='/api/v1/saved-answers/'+listed['saved_answers'][0]['id']
    assert client.patch(path,headers=teacher_other,json={'status':'off'}).status_code==404
    assert client.patch(path,headers=parent,json={'status':'off'}).status_code==403
    assert client.patch(path,headers=teacher,json={'status':'off'}).status_code==200
    assert find(saved_case) is None
    assert client.patch(path,headers=director,json={'status':'active'}).status_code==200
    assert find(saved_case)
    change(saved_case,'documents' if saved_case.mode=='db' else 'saved_answers',
           'status','superseded' if saved_case.mode=='db' else 'invalidated')
    assert client.patch(path,headers=teacher,json={'status':'active'}).status_code==409


@pytest.mark.parametrize('withdrawn, kinds', [('child_health', ['preference']), ('ai_processing', [])])
def test_memory_parent_needs_consent_for_each_kind(memory_backend, withdrawn, kinds):
    from sqlalchemy import text
    if memory_backend == 'db':
        with transaction() as c:
            c.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item=:item"),
                      {'user': seed.PARENT, 'item': withdrawn})
    else:
        for key in [k for k in store.state().consents if k[1] == seed.PARENT and k[2] == withdrawn]:
            del store.state().consents[key]
    save(memory_backend, [CARE, PREF])
    if memory_backend == 'db':
        with transaction() as c:
            assert sorted(c.scalars(text("SELECT kind FROM memories"))) == kinds
            assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='memory_candidate'")) == 0
    else:
        assert sorted(m.kind for m in store.state().memories.values()) == kinds
        assert not [n for n in store.state().notifications.values() if n.kind == 'memory_candidate']


def test_memory_parent_follows_ai_preference_without_repeat_words(memory_backend):
    """[TEST] 반복 낱말이 없어도 기억 AI가 선호로 고르면 선만 지나 저장해요."""
    body = '[TEST] 상담 연락은 문자로 받고 싶어요.'
    save(memory_backend, [dict(kind='preference', content=body)], body)
    if memory_backend == 'db':
        with transaction() as c:
            assert backend.memories.load_preferences(c, seed.ORG, seed.PARENT)[0]['content'] == body
    else:
        assert backend.memories.load_preferences(seed.ORG, seed.PARENT)[0]['content'] == body


def test_mock_after_request_uses_model_absent_fallback(memory_backend):
    """[TEST] 모의엔 기억 AI가 없어 DB '모델 없음' 대역과 같은 낱말 후보를 같은 선으로 저장해요."""
    if memory_backend != 'mock':
        pytest.skip('DB 모델 없음 대역은 tests/integration/db/test_memory_parent.py에서 봐요')
    care = '[TEST] 평소 낮잠 전에 책을 읽어 줘요.'
    req = store.state().requests[seed.DEMO_NOTE_REQUESTS[0]['id']]
    req.body, req.status = care + ' ' + PREF['content'], 'completed'
    backend.memories.after_request(req.id)
    rows = sorted((m.kind, m.confirm_status, m.content) for m in store.state().memories.values())
    assert rows == [('care_note', 'pending', care), ('preference', 'confirmed', PREF['content'])]
    req.body = '[TEST] 오늘만 ' + care
    for m in list(store.state().memories):
        del store.state().memories[m]
    backend.memories.after_request(req.id)
    assert not store.state().memories
