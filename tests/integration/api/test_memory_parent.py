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


def save(mode, candidates, body=None, existing=(), **changes):
    req = dict(id=uuid4(), org_id=seed.ORG, requester_id=seed.PARENT, child_id=seed.CHILDREN[0]['id'],
               body=body or '견과류 알레르기가 있어요. 평소 상담은 오후 4시 이후를 선호해요.', **changes)
    # 알림의 요청 FK를 위해 실제 접수 대신 기본 시드 요청을 출처로 써요.
    req['id'] = seed.DEMO_NOTE_REQUESTS[0]['id']
    if mode == 'db':
        with transaction() as c:
            backend.memories.save_parent_candidates(c, req, candidates, [x['display_name'] for x in seed.CHILDREN], existing)
    else:
        backend.memories.save_parent_candidates(req, candidates, [x['display_name'] for x in seed.CHILDREN], existing)
    return req


def load(mode, child_id, reader_id, **limits):
    if mode == 'db':
        with transaction() as c:
            return backend.memories.load_child_notes(c, seed.ORG, child_id, reader_id, **limits)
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
    model = Mock(spec=["json"])  # [TEST] 없는 observed 훅을 Mock이 자동으로 만들어 내지 않게 해요.
    model.json.return_value = {"child": ""}
    daily_note.write(model, {"note_date": "2026-12-16", "activities": "[TEST] 독서"}, child, [])
    assert model.json.call_count == 1
    assert json.loads(model.json.call_args.args[1])["care_notes"] == [
        dict(pickup, category="귀가"), dict(CARE, category="알레르기"), *reversed(recent[-5:])]


def test_every_allergy_and_medication_note_reaches_daily_note_but_never_a_reply(memory_backend):
    import json
    from unittest.mock import Mock
    from sqlalchemy import text
    from agents.graphs import answer, daily_note
    from app.modules.documents.answer import references

    notes = {"알레르기": ["견과류 알레르기가 있어요.", "달걀 알레르기가 있어요.", "우유 알레르기가 있어요."],
             "투약": ["시럽은 점심을 먹고 먹어요.", "안약은 낮잠 뒤에 넣어요.", "연고는 손을 씻고 발라요."]}
    for category, contents in notes.items():
        for content in contents:
            req = save(memory_backend, [dict(kind="care_note", content=content, structured={"category": category})], content)
    if memory_backend == "db":
        with transaction() as c:
            c.execute(text("UPDATE memories SET confirm_status='confirmed',confirmed_at=now()"))
    else:
        for m in store.state().memories.values():
            m.confirm_status = "confirmed"
    # DB는 실제 작성 경로처럼 상한과 관련 낱말을 함께 넘겨요.
    limits = dict(prompt_limits=True, query="우유") if memory_backend == "db" else {}
    model = Mock(spec=["json"])
    model.json.return_value = {"child": ""}
    child = {"display_name": "[TEST]", "care_notes": load(memory_backend, req["child_id"], seed.TEACHER, **limits)}
    daily_note.write(model, {"note_date": "2026-12-16", "activities": "[TEST] 독서"}, child, [])
    rows = json.loads(model.json.call_args.args[1])["care_notes"]
    assert sorted((r["category"], r["content"]) for r in rows) == sorted(
        (category, content) for category, contents in notes.items() for content in contents)
    model.json.return_value = {"text": "", "evidence": [], "no_evidence": True}
    # 문의 답변에서는 사실 근거로 못 쓰는 칸이라 메모를 읽지도 보내지도 않아요.
    context = references(dict(req, type="inquiry"), prompt_limits=True) if memory_backend == "db" else {}
    answer.write_answer("[TEST] 간식이 뭐예요?", [{"chunk_id": 1, "content": "[TEST] 간식 안내", "score": 1.0}], model, model, **context)
    replies = [str(call.args) for call in model.json.call_args_list[1:]]
    assert replies and not any(content in sent for sent in replies for contents in notes.values() for content in contents)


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


NEW_PREF = dict(kind="preference", content="[TEST] 오후 5시 이후에 통화해 주세요.", structured={"after": "17:00"})
NEW_CARE = dict(kind="care_note", content="[TEST] 쉬는 시간에는 책을 읽어 주세요.")


def listed(client, parent):
    return client.get("/api/v1/memories", headers=parent).json()["items"]


def decide(client, parent, row, choice="remember"):
    return client.post(f"/api/v1/memories/{row['id']}/confirm", headers=parent, json={"decision": choice})


@pytest.mark.parametrize("replace", [True, False])
def test_preference_update_or_uncertain(client, parent, memory_backend, replace):
    from app.modules.consultations.slots import preferred_or_memory
    save(memory_backend, [PREF])
    old, = listed(client, parent)
    save(memory_backend, [dict(NEW_PREF, replaces=old["id"] if replace else None)], NEW_PREF["content"], [old])
    if memory_backend == "db":
        with transaction() as c:
            prefs = backend.memories.load_preferences(c, seed.ORG, seed.PARENT)
    else:
        prefs = backend.memories.load_preferences(seed.ORG, seed.PARENT)
    assert [p["content"] for p in prefs] == [NEW_PREF["content"]] + ([] if replace else [PREF["content"]])
    assert preferred_or_memory(None, prefs) == {"after": "17:00"}
    new, history = listed(client, parent)
    assert history["content"] == old["content"]
    if replace:
        assert history["structured"]["superseded_by"] == new["id"] and history["structured"]["superseded_at"]
        save(memory_backend, [PREF])
        assert len(listed(client, parent)) == 3  # 끝난 선호는 중복 비교에서도 제외
    else:
        assert history == old


@pytest.mark.parametrize("choice", ["remember", "discard"])
def test_care_update_only_after_confirmation(client, parent, memory_backend, choice):
    save(memory_backend, [CARE])
    old, = listed(client, parent)
    assert decide(client, parent, old).status_code == 200
    save(memory_backend, [dict(NEW_CARE, replaces=old["id"])], NEW_CARE["content"], [old])
    new, history = listed(client, parent)
    assert new["structured"]["replaces"] == old["id"] and new["confirm_status"] == "pending"
    assert load(memory_backend, seed.CHILD, seed.TEACHER) == [CARE]
    assert decide(client, parent, new, choice).status_code == 200
    assert load(memory_backend, seed.CHILD, seed.TEACHER) == [NEW_CARE if choice == "remember" else CARE]
    after = listed(client, parent)[1]
    if choice == "remember":
        assert after["structured"]["superseded_by"] == new["id"]
    else:
        assert after == history


@pytest.mark.parametrize("invalid", ["owner", "child", "kind", "unseen"])
def test_replacement_scope(client, parent, memory_backend, invalid):
    from sqlalchemy import text
    save(memory_backend, [PREF if invalid == "kind" else CARE])
    old, = listed(client, parent)
    # AI 호출 뒤에 대상이 달라져도 저장 시점의 주인과 아이를 다시 대조해요.
    if invalid in ("owner", "child"):
        owner = seed.PARENT_OTHER if invalid == "owner" else seed.PARENT
        child = seed.CHILD_OTHER if invalid == "child" else seed.CHILD
        if memory_backend == "db":
            with transaction() as c:
                c.execute(text("UPDATE memories SET owner_id=:owner,child_id=:child"), {"owner": owner, "child": child})
        else:
            m = store.state().memories[old["id"]]
            m.owner_id, m.child_id = owner, child
    save(memory_backend, [dict(NEW_CARE, replaces=old["id"])], NEW_CARE["content"], [] if invalid == "unseen" else [old])
    new = listed(client, parent)[0]
    assert new["content"] == NEW_CARE["content"] and "replaces" not in new["structured"]
    assert decide(client, parent, new).status_code == 200
    if memory_backend == "db":
        with transaction() as c:
            data = c.scalar(text("SELECT structured FROM memories WHERE id=:id"), {"id": old["id"]})
    else:
        data = store.state().memories[old["id"]].structured
    assert data == old["structured"]


def test_invalid_preference_target_keeps_original(client, parent, memory_backend):
    save(memory_backend, [PREF])
    old, = listed(client, parent)
    save(memory_backend, [dict(NEW_PREF, replaces=str(old["id"]))], NEW_PREF["content"], [old])
    assert listed(client, parent)[1] == old
    other = dict(kind="preference", content="[TEST] 짧은 문자를 원해요.", replaces=old["id"])
    save(memory_backend, [other], other["content"], [])
    assert listed(client, parent)[2] == old


def test_superseded_pending_no_longer_actionable(client, parent, memory_backend):
    req = save(memory_backend, [CARE])
    old, = listed(client, parent)
    save(memory_backend, [dict(NEW_CARE, replaces=old["id"])], NEW_CARE["content"], [old])
    assert decide(client, parent, listed(client, parent)[0]).status_code == 200
    assert decide(client, parent, old).status_code == 409
    assert client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()["memory_candidates"] == []
    age_memory(memory_backend, old, 15)
    assert backend.memories.expire_care_candidates() == 1
    assert listed(client, parent)[1]["structured"] == {}


def age_memory(memory_backend, row, days):
    from datetime import timedelta
    from sqlalchemy import text
    if memory_backend == "db":
        with transaction() as c:
            c.execute(text("UPDATE memories SET created_at=now()-make_interval(days => :days) WHERE id=:id"),
                      {"days": days, "id": row["id"]})
    else:
        store.state().memories[row["id"]].created_at -= timedelta(days=days)


def test_expire_unanswered_care_only(client, parent, memory_backend):
    save(memory_backend, [CARE])
    assert decide(client, parent, listed(client, parent)[0]).status_code == 200
    save(memory_backend, [NEW_CARE], NEW_CARE["content"])
    recent = dict(kind="care_note", content="[TEST] 쉴 때는 음악을 틀어 주세요.")
    save(memory_backend, [recent], recent["content"])
    for row, days in zip(listed(client, parent), [13, 15, 15], strict=True):
        age_memory(memory_backend, row, days)
    assert backend.memories.expire_care_candidates() == 1
    assert backend.memories.expire_care_candidates() == 0
    rows = {r["confirm_status"]: r for r in listed(client, parent)}
    assert rows["pending"]["content"] == recent["content"] and rows["confirmed"]["content"] == CARE["content"]
    assert rows["discarded"]["content"] == "" and rows["discarded"]["structured"] == {}
    assert decide(client, parent, rows["discarded"]).status_code == 409
