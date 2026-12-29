"""[TEST] 자료 내리기의 일정·식단·작업 중 경계를 실제 격리 PostgreSQL에서 확인해요."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import calendar, documents, ingest, menu_book, reading_review, search

BASE = '/api/v1/documents'
DAY = date(2027, 1, 4)
AT = datetime(2026, 12, 28, 10, tzinfo=KST)


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    from app.modules.documents import answer
    monkeypatch.setattr(answer, "graph_enabled", lambda: False)


def headers(who=seed.TEACHER):
    return {'Authorization': 'Bearer '+issue_token(users.get_user(who))}


def doc(client, label, *, rooms=(seed.CLASS_STAR,), kind='notice'):
    response = client.post(BASE, headers=headers(seed.DIRECTOR), files={'file': ('[TEST] 자료.txt', f'[TEST] {label}'.encode(), 'text/plain')},
                           data={'doc_type':kind, 'visibility':'all', 'effective_from':'2026-12-28',
                                 'classroom_ids':list(map(str,rooms))})
    assert response.status_code == 202, response.text
    return UUID(response.json()['document']['id'])


def event(conn, document, *, occasion=None, day=DAY, end=None, closed=False, who=seed.TEACHER, status='confirmed'):
    return conn.scalar(text("""INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,occasion,status,confirmed_by,confirmed_at)
        VALUES (:org,:doc,:title,:day,:end,:closed,:occasion,:status,:who,:at) RETURNING id"""),
        dict(org=seed.ORG,doc=document,title='[TEST] 쉬는 날' if closed else '[TEST] 행사',day=day,end=end,closed=closed,occasion=occasion or uuid4(),status=status,
             who=who if status=='confirmed' else None,at=AT if status=='confirmed' else None))


def detail(client, key, who=seed.TEACHER):
    response=client.get(f'{BASE}/{key}',headers=headers(who))
    assert response.status_code == 200, response.text
    return response.json()['document']


def test_withdraw_counts_only_unique_events_and_transfers_confirmation(db_client, seeded_db):
    first, other = doc(db_client,'내림'), doc(db_client,'남김')
    occasion=uuid4()
    with seeded_db.begin() as c:
        event(c,first,occasion=occasion)
        kept=event(c,other,occasion=occasion,status='pending')
        for n in range(1,4):
            event(c,first,day=DAY+timedelta(days=n))
        event(c,other,occasion=occasion,day=DAY+timedelta(days=9),status='pending')
    assert detail(db_client,first)['withdraw'] == dict(allowed=True,events=3,closed_days=0,menu_days=0)
    assert db_client.delete(f'{BASE}/{first}',headers=headers()).status_code == 204
    with seeded_db.connect() as c:
        row=c.execute(text('SELECT status,confirmed_by,confirmed_at FROM org_events WHERE id=:id'),dict(id=kept)).one()
        assert tuple(row)==('confirmed',seed.TEACHER,AT)
        assert {e['document_id'] for e in calendar.events(c,seed.ORG)} == {other}
        assert not any(r['document_id']==first for r in search.active_chunks(c,seed.ORG,['notice'],seed.CLASS_STAR,date(2026,12,29)))


def test_withdraw_keeps_existing_confirmation(db_client, seeded_db):
    first,other=doc(db_client,'첫 확인'),doc(db_client,'앞서 확인')
    occasion=uuid4()
    with seeded_db.begin() as c:
        event(c,first,occasion=occasion)
        kept=event(c,other,occasion=occasion,who=seed.DIRECTOR)
    assert detail(db_client,first)['withdraw']['events']==0
    assert db_client.delete(f'{BASE}/{first}',headers=headers()).status_code==204
    with seeded_db.connect() as c:
        assert c.scalar(text('SELECT confirmed_by FROM org_events WHERE id=:id'),dict(id=kept))==seed.DIRECTOR


def test_withdraw_closed_class_material_is_director_only(db_client, seeded_db):
    key=doc(db_client,'쉬는 날')
    with seeded_db.begin() as c:
        event(c,key,closed=True)
    assert detail(db_client,key)['withdraw']==dict(allowed=False,events=0,closed_days=1,menu_days=0)
    assert db_client.delete(f'{BASE}/{key}',headers=headers()).status_code==403
    assert db_client.delete(f'{BASE}/{key}',headers=headers(seed.DIRECTOR)).status_code==204


def test_withdraw_org_material_lost_outside_remaining_class(db_client, seeded_db):
    first, other = doc(db_client, '원 전체', rooms=()), doc(db_client, '한 반만 남음')
    occasion = uuid4()
    with seeded_db.begin() as c:
        event(c, first, occasion=occasion)
        kept = event(c, other, occasion=occasion, status='pending')
        for key in (first, other):
            event(c, key, closed=True, end=DAY+timedelta(days=1))
            meal(c, key, '[TEST] 밥')
    assert detail(db_client, first, seed.DIRECTOR)['withdraw'] == dict(allowed=True, events=1, closed_days=2, menu_days=1)
    assert db_client.delete(f'{BASE}/{first}', headers=headers(seed.DIRECTOR)).status_code == 204
    with seeded_db.connect() as c:
        assert c.execute(text('SELECT status,confirmed_by,confirmed_at FROM org_events WHERE id=:id'), dict(id=kept)).one() == ('confirmed', seed.TEACHER, AT)


def test_withdraw_remaining_classes_cover_all_readers(db_client, seeded_db):
    first = doc(db_client, '원 전체', rooms=())
    remaining = [doc(db_client, f'반별 사본 {room}', rooms=(room,)) for room in (seed.CLASS_STAR, seed.CLASS_SUN)]
    occasion = uuid4()
    with seeded_db.begin() as c:
        for key in (first, *remaining):
            event(c, key, occasion=occasion)
            event(c, key, closed=True, end=DAY+timedelta(days=1))
            meal(c, key, '[TEST] 밥')
    assert detail(db_client, first, seed.DIRECTOR)['withdraw'] == dict(allowed=True, events=0, closed_days=0, menu_days=0)
    with seeded_db.begin() as c:
        c.execute(text("UPDATE documents SET visibility='staff' WHERE id=:id"), dict(id=remaining[1]))
    assert detail(db_client, first, seed.DIRECTOR)['withdraw'] == dict(allowed=True, events=1, closed_days=2, menu_days=1)
    with seeded_db.begin() as c:
        c.execute(text("UPDATE documents SET visibility='staff' WHERE id=:id"), dict(id=first))
    assert detail(db_client, first, seed.DIRECTOR)['withdraw'] == dict(allowed=True, events=0, closed_days=0, menu_days=0)


def test_withdraw_detail_does_not_wait_for_calendar_lock(db_client, seeded_db, monkeypatch):
    from app.modules.documents import withdraw
    key = doc(db_client, '잠금 중에도 읽기', rooms=())
    with ThreadPoolExecutor(1) as pool:
        with seeded_db.begin() as c:
            calendar.lock(c, seed.ORG)
            assert pool.submit(detail, db_client, key, seed.DIRECTOR).result(timeout=3)['withdraw']['allowed']
            def must_not_calculate(*args):
                pytest.fail('[TEST] 보호자에게 내리기 수를 계산했어')
            monkeypatch.setattr(withdraw, 'materials', must_not_calculate)
            assert pool.submit(detail, db_client, key, seed.PARENT).result(timeout=3)['withdraw'] is None


def test_withdraw_twice_concurrently_records_once(db_client, seeded_db):
    key=doc(db_client,'동시 내림')
    user=users.get_user(seed.TEACHER)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: documents.withdraw(user,key),range(2)))
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM events WHERE detail->>'operation'='document_withdrawn' AND detail->>'document_id'=:id"),dict(id=str(key)))==1


def test_withdraw_processing_cannot_become_active_later(db_client, seeded_db, monkeypatch):
    from app.modules.documents import answer
    key=doc(db_client,'처리 중')
    with seeded_db.begin() as c:
        c.execute(text('DELETE FROM document_chunks WHERE document_id=:id'),dict(id=key))
        c.execute(text("UPDATE documents SET ingest_status='running' WHERE id=:id"),dict(id=key))
    original=ingest._parsed_from_upload
    def parsed(*args,**kw):
        result=original(*args,**kw)
        documents.withdraw(users.get_user(seed.TEACHER),key)
        return result
    monkeypatch.setattr(answer,'graph_enabled',lambda:False)
    monkeypatch.setattr(ingest,'_parsed_from_upload',parsed)
    ingest.run_ingest(key,b'[TEST] processing',None)
    with seeded_db.connect() as c:
        assert c.scalar(text('SELECT status FROM documents WHERE id=:id'),dict(id=key))=='superseded'
        assert not c.scalar(text('SELECT count(*) FROM document_chunks WHERE document_id=:id'),dict(id=key))
    assert detail(db_client,key)['reading_review'] is None


def meal(conn,key,name,day=DAY):
    conn.execute(text("""INSERT INTO menu_book(org_id,document_id,day,meal,dishes,status)
        VALUES (:org,:doc,:day,'점심',CAST(:dishes AS jsonb),'pending')"""),dict(org=seed.ORG,doc=key,day=day,
        dishes=json.dumps([dict(name=name,marks='',numbers=[])])))


def test_withdraw_menu_falls_back_then_becomes_empty(db_client, seeded_db):
    first,other=doc(db_client,'내릴 식단',kind='menu'),doc(db_client,'남길 식단',kind='menu')
    with seeded_db.begin() as c:
        meal(c,first,'[TEST] 죽')
        meal(c,other,'[TEST] 밥')
    assert detail(db_client,first)['withdraw']['menu_days']==0
    assert db_client.delete(f'{BASE}/{first}',headers=headers()).status_code==204
    with seeded_db.connect() as c:
        rows=menu_book.fetch(c,seed.ORG,seed.CLASS_STAR,DAY,DAY)
        assert {r['document_id'] for r in rows}=={other}
        assert menu_book.select_day(rows,DAY)[0][0]['dishes'][0]['name']=='[TEST] 밥'
    assert detail(db_client,other)['withdraw']['menu_days']==1
    assert db_client.delete(f'{BASE}/{other}',headers=headers()).status_code==204
    with seeded_db.connect() as c:
        assert menu_book.note_menu(c,seed.ORG,seed.CLASS_STAR,DAY) is None


def test_withdraw_resyncs_reminders_and_hides_review_questions(db_client, seeded_db, monkeypatch, open_days):
    from dataclasses import replace
    from app.core import config
    from app.modules.documents import compare_review, menu_questions
    key=doc(db_client,'내릴 행사',rooms=())
    other=doc(db_client,'남는 원문',rooms=())
    user=users.get_user(seed.DIRECTOR)
    monkeypatch.setattr(config,'settings',replace(config.settings,agent_design='a'))
    with seeded_db.begin() as c:
        tomorrow=datetime.now(KST).date()+timedelta(days=1)
        event(c,key,day=tomorrow)
        calendar.sync_reminders(c,seed.ORG)
        from app.modules.consultations.ports import open_document_check
        from app.modules.orchestration.store import enqueue_document
        enqueue_document(c,seed.ORG,key,'doc_compare')
        dispatch=c.scalar(text("SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind='doc_compare' AND source_id=:id"),dict(org=seed.ORG,id=str(key)))
        open_document_check(c,seed.ORG,dispatch,str(uuid4()),[
            dict(document_id=str(d),side=side,chunk=0,line=1,days=[str(DAY)],value=str(DAY))
            for d,side in ((key,'new'),(other,'old'))],dict(what='[TEST] 날짜',closed=False))
        assert compare_review.unsettled(c,seed.ORG)
        meal(c,key,'밥',tomorrow)
        c.execute(text("INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status) VALUES (:org,:owner,:child,'care_note','[TEST] 키위 알레르기',CAST(:data AS jsonb),'confirmed')"),dict(org=seed.ORG,owner=seed.PARENT,child=seed.CHILD,data=json.dumps(dict(category='알레르기',items=['키위']))))
        c.execute(text("INSERT INTO menu_answers(org_id,document_id,item) VALUES (:org,:doc,'키위')"),dict(org=seed.ORG,doc=key))
        assert menu_questions.questions(c,seed.ORG,key)
        before=list(c.scalars(text("SELECT dedupe_key FROM notifications WHERE dedupe_key LIKE 'calendar:%'")))
        assert before
    monkeypatch.setattr(reading_review,'_archive',lambda *a,**k:(None,{},dict(doubt=[dict(page=1,text='[TEST] 의심 줄',box=None)],marks=[])))
    with seeded_db.connect() as c:
        assert reading_review.view(user,ingest._row(c,seed.ORG,key))['lines']
    assert db_client.delete(f'{BASE}/{key}',headers=headers(seed.DIRECTOR)).status_code==204
    with seeded_db.connect() as c:
        assert not compare_review.unsettled(c,seed.ORG)
        assert not c.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key=ANY(:keys) AND status='pending'"),dict(keys=before))
        row=ingest._row(c,seed.ORG,key)
        assert not compare_review.view(user,row).get('conflicts', [])
        assert not menu_questions.questions(c,seed.ORG,key)
    assert reading_review.view(user,row) is None


def test_withdraw_preserves_draft_sent_notes_and_sent_reply(db_client, seeded_db):
    key=doc(db_client,'기록을 보존할 식단',kind='menu')
    content=dict(items=[dict(key='meal',value='[TEST] 이미 작성한 식사 줄',source=dict(type='document',document_id=str(key)))])
    with seeded_db.begin() as c:
        inp=c.scalar(text("INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id) VALUES (:org,:room,:day,:who) RETURNING id"),dict(org=seed.ORG,room=seed.CLASS_STAR,day=DAY,who=seed.TEACHER))
        for child,status in ((seed.CHILD,'draft'),(seed.demo_id('503'),'sent')):
            c.execute(text("INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,ai_original,confirmed_by,confirmed_at) VALUES (:org,:inp,:child,:day,:status,CAST(:body AS jsonb),CAST(:body AS jsonb),:who,:at)"),dict(org=seed.ORG,inp=inp,child=child,day=DAY,status=status,body=json.dumps(content),who=seed.TEACHER,at=AT))
        rid=c.scalar(text("INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,status) VALUES (:org,:room,:child,:who,:key,'inquiry','[TEST] 이미 끝난 문의','sent_or_booked') RETURNING id"),dict(org=seed.ORG,room=seed.CLASS_STAR,child=seed.CHILD,who=seed.PARENT,key=str(uuid4())))
        msg=c.scalar(text("INSERT INTO request_messages(org_id,request_id,sender_type,body) VALUES (:org,:rid,'agent','[TEST] 이미 보낸 답') RETURNING id"),dict(org=seed.ORG,rid=rid))
        before=c.execute(text('SELECT id,status,content,ai_original FROM daily_notes WHERE input_id=:inp ORDER BY id'),dict(inp=inp)).all()
    assert db_client.delete(f'{BASE}/{key}',headers=headers()).status_code==204
    with seeded_db.connect() as c:
        assert c.execute(text('SELECT id,status,content,ai_original FROM daily_notes WHERE input_id=:inp ORDER BY id'),dict(inp=inp)).all()==before
        assert c.scalar(text('SELECT body FROM request_messages WHERE id=:id'),dict(id=msg))=='[TEST] 이미 보낸 답'
