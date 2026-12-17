"""[TEST] A 기준 판의 작은 결정별 측정. 외부 모델과 알림 전송은 호출하지 않아요."""
import inspect
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from pathlib import Path
from statistics import mean
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from tests.conftest import db_engine
from tests.integration.db.test_a_reviews import database, assign, REPLY, ORG
from app.mock import seed

OUT = Path(__file__).resolve().parent


def save(rid, cases, summary, **extra):
    target = OUT if OUT.name == rid else OUT / rid
    target.mkdir(exist_ok=True)
    payload = dict(commit="ad2958df", cases=cases, summary=summary, model_calls=0, **extra)
    (target / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", rid, summary)


def test_failed_reply_edits(database, monkeypatch):
    from fastapi import BackgroundTasks
    from app.api.schemas.actions import DecisionIn
    from app.core import users
    from app.core.errors import ApiError
    from app.modules.cards import cards

    cases = []
    evidence = {k: [{"source": v, "marker": "[TEST]"}] for k, v in (
        ("note_evidence", "daily_note"), ("record_evidence", "daily_record"), ("care_evidence", "care_request"))}
    teacher = users.get_user(seed.TEACHER)
    for i in range(20):
        original = f"[TEST] 모레 준비물은 빨간 모자예요. 사례 {i}."
        variants = [("approve", original), ("spaces", " \n" + original + "\t "),
                    ("cosmetic", original + " 감사합니다."),
                    ("corrected", original.replace("빨간", "파란"))]
        for kind, edited in variants:
            with database.begin() as conn:
                rid = conn.scalar(text("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,
                    client_request_id,type,body,status,assignee_id)
                    VALUES (:org,:room,:child,:parent,gen_random_uuid()::text,'inquiry','[TEST]',
                    'awaiting_review',:teacher) RETURNING id"""),
                    dict(org=ORG, room=seed.CLASS_STAR, child=seed.CHILD, parent=seed.PARENT, teacher=seed.TEACHER))
                cid = conn.scalar(text("""INSERT INTO cards(org_id,kind,request_id,assignee_id,status,draft,check_result)
                    VALUES (:org,'reply_draft',:rid,:teacher,'pending',CAST(:draft AS jsonb),
                    CAST(:check AS jsonb)) RETURNING id"""),
                    dict(org=ORG,rid=rid,teacher=seed.TEACHER,draft=json.dumps(dict(text=original,**evidence)),
                         check=json.dumps(dict(passed=False,reason='[TEST] 준비물 색상 오류'))))
            body = DecisionIn(version=1, decision="approve" if kind=="approve" else "edit_approve",
                              edited_content=None if kind=="approve" else {"text": edited})
            try:
                cards.decide(teacher, cid, body, BackgroundTasks())
                status = 200
            except ApiError as exc:
                status = exc.status
            with database.connect() as conn:
                card = conn.execute(text("SELECT status,draft FROM cards WHERE id=:id"),dict(id=cid)).one()
                sent = conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid"),dict(rid=rid))
            assert status == (409 if kind in ("approve","spaces") else 200)
            assert sent == (0 if status==409 else 1)
            assert all(card.draft[k] == v for k,v in evidence.items())
            cases.append(dict(case=i+1,variant=kind,status=status,sent=sent,evidence_preserved=True,
                              known_error_remaining="빨간" in card.draft["text"]))
    summary={kind:dict(cases=len(g:=[r for r in cases if r['variant']==kind]),
                      approved=sum(r['status']==200 for r in g),
                      approved_with_error=sum(r['status']==200 and r['known_error_remaining'] for r in g))
             for kind in ('approve','spaces','cosmetic','corrected')}
    save("검수·안전-17",cases,summary,limits="수정 뒤 모델 재검사와 교사 실제 판단 정확도는 측정하지 않아요.")


def test_partial_preservation():
    from tests.unit.test_daily_note_graph import Script, payload, kid
    from agents.graphs.daily_note import draft_daily_notes
    from agents.llm import ModelError
    from app.core.note_activities import normalize_suggestions
    cases=[]
    for i in range(20):
        attempt=1+i%2
        failure=ModelError if i%4<2 else "transport"
        drafts=[{"child":f"[TEST] {j}번째 놀이 문장", "requests":[]} for j in range(attempt)]
        writer=Script(*drafts,failure)
        checker=Script({"checks":[{"item_key":"child","kind":"not_in_memo",
                                  "problem":"[TEST] 원 메모 확인", "action":"[TEST] 직접 확인"}]})
        [note]=draft_daily_notes(payload([kid("a","가온","[TEST] 놀이 메모")]),writer,checker)
        preserved=next(r['value'] for r in note['content']['items'] if r['key']=='child')==drafts[-1]['child']
        flags={r['kind'] for r in note['open_checks']}
        assert preserved and {'not_in_memo','return_limit'}<=flags
        cases.append(dict(group='rewrite',case=i+1,attempt=attempt,preserved=preserved,
                          flagged=True,handoff=note['handoff_reason']))
        pid=str(seed.demo_id('111'))
        valid=[dict(title=f"[TEST] 활동 {i}-{j}",text="[TEST] 함께 놀았어요",photo_ids=[pid],
                    cover_photo_id=pid,sources=['photo'],confirmed=False) for j in range(3)]
        invalid=[dict(valid[0],title=''),dict(valid[0],confirmed='yes')]
        got=normalize_suggestions({'activities':[valid[0],invalid[0],valid[1],invalid[1],valid[2]]},
                                  dict(photo_ids=[pid],teacher_text='',daily_records=[]))
        assert len(got.activities)==3 and all(x.check_note and not x.confirmed for x in got.activities)
        assert [x.title for x in got.activities]==[x['title'] for x in valid]
        cases.append(dict(group='mixed',case=i+1,input_valid=3,input_invalid=2,retained=len(got.activities),
                          excluded=2,missing_check_notes=0))
    save('검수·안전-18',cases,dict(rewrite_cases=20,preserved=20,missing_rewrite_flags=0,
        mixed_cases=20,valid_retained=60,invalid_excluded=40,missing_candidate_flags=0))


def test_concurrent_replacement(database):
    from dataclasses import replace
    from app.modules.cards import commands as cards
    cases=[]
    for case in range(20):
        scenario=['human_pending','human_in_review','sent','agent','untouched'][case%5]
        with database.begin() as conn:
            did=assign(conn)
            cid=cards.save_card(conn,ORG,did,REPLY)
            rid=cards.get_card(conn,ORG,cid)['request_id']
        protected=scenario.startswith('human') or scenario=='sent'
        human=database.connect()
        tx=human.begin()
        human.execute(text('SELECT id FROM requests WHERE id=:id FOR UPDATE'),dict(id=rid))
        human.execute(text('SELECT id FROM cards WHERE id=:id FOR UPDATE'),dict(id=cid))
        version=1
        if scenario!='untouched':
            status='done' if scenario=='sent' else ('in_review' if scenario=='human_in_review' else 'pending')
            human.execute(text("UPDATE cards SET version=2,status=:status,draft=CAST(:draft AS jsonb) WHERE id=:id"),
                          dict(id=cid,status=status,draft=json.dumps({'text':'[TEST] 先 저장 문장'})))
            version=2
            if scenario=='agent':
                human.execute(text("""INSERT INTO events(org_id,request_id,card_id,action,actor_type,agent_name,detail)
                    VALUES (:org,:rid,:cid,'drafted','agent','supervisor',CAST(:detail AS jsonb))"""),
                    dict(org=ORG,rid=rid,cid=cid,detail=json.dumps(dict(card_version=2))))
        before=dict(human.execute(text('SELECT * FROM cards WHERE id=:id'),dict(id=cid)).mappings().one())
        pid=[]
        def recheck():
            with database.begin() as worker:
                pid.append(worker.scalar(text('SELECT pg_backend_pid()')))
                worker.execute(text("SET LOCAL statement_timeout='10s'"))
                cards.update_card(worker,ORG,cid,version,{'draft':{'text':'[TEST] 재점검 결과'}})
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(recheck)
                deadline=monotonic()+5
                locked=False
                while monotonic()<deadline:
                    if pid:
                        with database.connect() as monitor:
                            locked=monitor.scalar(text("SELECT wait_event_type='Lock' FROM pg_stat_activity WHERE pid=:pid"),dict(pid=pid[0]))
                        if locked: break
                    sleep(.01)
                assert locked, '작업자의 실제 잠금 대기를 확인해야 해요'
                tx.commit()
                future.result(timeout=12)
        finally:
            if tx.is_active:tx.rollback()
            human.close()
        with database.connect() as conn:
            after=dict(conn.execute(text('SELECT * FROM cards WHERE id=:id'),dict(id=cid)).mappings().one())
            review=cards.reviews(conn,ORG,did)[0]
        same=after==before
        assert same==protected
        assert (review['status']=='on_hold')==protected
        assert protected or after['draft']['text']=='[TEST] 재점검 결과'
        cases.append(dict(case=case+1,scenario=scenario,lock_wait_observed=bool(locked),protected=protected,
                          card_unchanged=same,review_status=review['status'],version_before=version,version_after=after['version']))
    save('검수·안전-20',cases,dict(cases=20,observed_lock_waits=20,protected=12,overwrites=0,
        allowed_replacements=8,false_holds=0),limits='교사 변경을 저장하는 거래는 가상으로 구성하고 실제 잠금과 재점검 저장을 겹쳤어요.')


def test_teacher_assignment(database):
    from app.modules.requests.commands import homeroom_teacher
    cases=[]
    with database.connect() as conn:
        conn.execute(text("""INSERT INTO classroom_staff(org_id,classroom_id,user_id,is_homeroom,created_at)
            VALUES (:org,:room,:other,true,now()) ON CONFLICT DO NOTHING"""),
            dict(org=ORG,room=seed.CLASS_STAR,other=seed.TEACHER_OTHER))
        conn.execute(text("""UPDATE classroom_staff SET is_homeroom=true,valid_from=NULL,valid_to=NULL,
            created_at=now()-interval '1 day' WHERE classroom_id=:room AND user_id=:teacher"""),
            dict(room=seed.CLASS_STAR,teacher=seed.TEACHER))
        conn.execute(text("UPDATE users SET is_active=true WHERE id IN (:a,:b)"),dict(a=seed.TEACHER,b=seed.TEACHER_OTHER))
        for scenario in ('equal','slow_first','replacement'):
            for policy in ('fixed','round_robin'):
                available={str(seed.TEACHER):0,str(seed.TEACHER_OTHER):0}
                counts=Counter(); waits=[]; jobs=[]
                for i in range(20):
                    conn.execute(text('UPDATE users SET is_active=:active WHERE id=:id'),
                                 dict(active=not(scenario=='replacement' and i>=10),id=seed.TEACHER))
                    fixed=homeroom_teacher(conn,dict(org_id=ORG,classroom_id=seed.CLASS_STAR))
                    choices=[str(seed.TEACHER_OTHER)] if scenario=='replacement' and i>=10 else list(available)
                    selected=str(fixed) if policy=='fixed' else choices[i%len(choices)]
                    assert str(fixed)==str(seed.TEACHER_OTHER if scenario=='replacement' and i>=10 else seed.TEACHER)
                    duration=10 if scenario=='slow_first' and selected==str(seed.TEACHER) else 5
                    started=max(i,available[selected]); wait=started-i
                    available[selected]=started+duration; counts[selected]+=1;waits.append(wait)
                    jobs.append(dict(arrival=i,teacher=selected,wait=wait,finish=available[selected]))
                cases.append(dict(scenario=scenario,policy=policy,counts=dict(counts),
                                  average_wait=round(mean(waits),2),max_wait=max(waits),jobs=jobs))
        conn.rollback()
    save('구조-16',cases,{f"{r['scenario']}:{r['policy']}":dict(average_wait=r['average_wait'],max_wait=r['max_wait'],counts=r['counts']) for r in cases},
         limits='처리時間과 도착 간격을 정한 가상 대기열이며 실제 교사 응답 시간을 뜻하지 않아요.')


def test_item_deadline(monkeypatch):
    from app.modules.orchestration import entry
    from app.modules.requests import runner
    from app.modules.orchestration.interfaces import WorkItem
    current=entry._Run.draft
    source=inspect.getsource(current)
    shared_source=source.replace('min(self.save_by, monotonic() + runner.AI_TIMEOUT_SECONDS)','min(self.save_by, 180.0)')
    assert shared_source!=source
    import textwrap
    namespace=dict(vars(entry));exec(textwrap.dedent(shared_source),namespace)
    shared=namespace['draft']; cases=[]
    for a in (40,100,160,180,200):
        for b in (40,100,160,180,200):
            for policy,method in (('shared',shared),('current',current)):
                clock=[0.0];pending=[]
                monkeypatch.setattr(entry,'monotonic',lambda:clock[0])
                shared.__globals__['monotonic']=lambda:clock[0]
                class Future:
                    def __init__(self,delay):self.delay=delay;self.complete=False
                    def result(self,timeout=None):
                        if timeout is not None and self.delay>timeout:
                            clock[0]+=timeout;raise TimeoutError
                        clock[0]+=self.delay;self.complete=True;return 'ok'
                    def done(self):return self.complete
                monkeypatch.setattr(runner,'start',lambda fn,*args: Future(pending.pop(0)))
                obj=object.__new__(entry._Run);obj.save_by=295.;obj.timeouts=set();obj.reply=SimpleNamespace(draft_answer=lambda:None)
                pending.extend([a,b]);outputs=[]
                for seq in (1,2):
                    item=WorkItem(seq,'inquiry');result=method(obj,None,item,[])
                    outputs.append(dict(seq=seq,handoff=item in obj.timeouts,elapsed=clock[0],deadline=obj.reply_deadline))
                cases.append(dict(delays=[a,b],policy=policy,items=outputs,handoffs=len(obj.timeouts)))
    save('구조-17',cases,{p:dict(pairs=25,handoffs=sum(r['handoffs'] for r in cases if r['policy']==p),
          second_handoffs=sum(r['items'][1]['handoff'] for r in cases if r['policy']==p)) for p in ('shared','current')},
         limits='가상 시계와 반환 지연 대역을 사용했어요. 실제 모델 지연과 중단 뒤 작업 종료는 측정하지 않아요.')


def test_document_limits(monkeypatch):
    import tracemalloc
    from fastapi import Response, UploadFile
    from app.api.routes import resources
    from app.core import document_text
    from app.modules.documents.parsing import DocumentFormatError
    from tests.document_formats import document_bytes
    mib=1024*1024;cases=[]
    fake=SimpleNamespace(upload=lambda user,name,data,*args: ({'text':document_text.extract_text(name,data)},True),
        view=lambda doc:dict(ingest_status='succeeded',text=doc['text']))
    monkeypatch.setattr(resources.backend,'documents',fake)
    for suffix in ('txt','docx'):
        for ratio in (.5,1.9,2.1,4.9,5.1):
            content='[TEST] '+('a '*int(ratio*mib/2))
            data=content.encode() if suffix=='txt' else document_bytes('docx',content)
            for cap in (2,5):
                monkeypatch.setattr(resources,'MAX_DOCUMENT_BYTES',cap*mib)
                monkeypatch.setattr(document_text,'MAX_DOCUMENT_BYTES',cap*mib)
                tracemalloc.start();status='accepted';size=0
                try:
                    result=resources.upload_document(Response(),UploadFile(filename='[TEST].'+suffix,file=BytesIO(data)),
                        'notice','all',date(2026,12,17),[],[],None,SimpleNamespace())
                    size=len(result['document']['text'])
                except DocumentFormatError:status='expanded_rejected'
                except Exception as error:
                    from app.core.errors import ApiError
                    if isinstance(error,ApiError) and error.status==413:status='upload_rejected'
                    else:raise
                _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
                cases.append(dict(suffix=suffix,nominal_mib=ratio,upload_bytes=len(data),cap_mib=cap,
                    status=status,extracted_chars=size,peak_python_bytes=peak))
    save('문의·민원-11',cases,{str(cap):dict(cases=10,rejected=sum(r['status']!='accepted' for r in cases if r['cap_mib']==cap),
        max_peak_python_bytes=max(r['peak_python_bytes'] for r in cases if r['cap_mib']==cap)) for cap in (2,5)},
        limits='Python 추적 메모리이며 실제 원 자료의 분포·프로세스 전체 메모리·DB 적재를 측정하지 않아요. 영문 가상 파일과 저장 경계 대역을 사용했어요.')


def test_query_windows(monkeypatch):
    import textwrap
    from app.modules.documents import reply_service as reply, search
    source=inspect.getsource(reply._candidates); variants={'tail':reply._candidates}
    for policy,expression in (('head','req["body"].strip()[:tools.MAX_QUERY]'),('all','req["body"].strip()')):
        modified=source.replace('req["body"].strip()[-tools.MAX_QUERY:]',expression);assert modified!=source
        namespace=dict(vars(reply));exec(textwrap.dedent(modified),namespace);variants[policy]=namespace['_candidates']
    cases=[]
    for position in ('head','middle','tail'):
        for i in range(10):
            clue=f'행사단서{i:02d}'
            filler='일상 이야기 '*30
            body={'head':clue+' '+filler+filler,'middle':filler+clue+' '+filler,'tail':filler+filler+clue}[position]
            corpus=[dict(chunk_id=1,document_title='[TEST] 행사 안내',location='본문',effective_from=date(2026,12,1),
                         content=clue+' 준비물은 파란 모자예요.',vector_score=None),
                    dict(chunk_id=2,document_title='[TEST] 일반 안내',location='본문',effective_from=date(2026,12,1),
                         content='일상 이야기',vector_score=None)]
            queries=[]
            def documents(conn,org,scope,job,kind,query):
                queries.append(query)
                return search.rank(corpus,query,date(2026,12,17),5) if kind=='notice' else []
            monkeypatch.setattr(reply,'documents',documents)
            for policy,method in variants.items():
                # 대조 함수의 전역도 같은 자료 조회 대역으로 묶어요.
                if policy!='tail':method.__globals__['documents']=documents
                found=method(None,SimpleNamespace(org_id=ORG),dict(type='complaint',body=body),[])
                included=any(row['chunk_id']==1 for row in found)
                cases.append(dict(position=position,case=i+1,policy=policy,chars=len(queries[-1]),
                                  clue_retained=clue in queries[-1],answer_included=included,
                                  chunk_ids=[r['chunk_id'] for r in found]))
    save('문의·민원-12',cases,{p:{pos:sum(r['answer_included'] for r in cases if r['policy']==p and r['position']==pos)
        for pos in ('head','middle','tail')} for p in ('head','tail','all')},
        limits='단서를 앞·가운데·뒤에 고르게 둔 가상 문장과 낱말 검색이에요. 전체 글 대조는 도구 100자 제한을 우회한 오프라인 기준이며 운영 적용안이 아니에요.')
