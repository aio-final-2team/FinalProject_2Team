"""[TEST] 서버 결정 네 줄의 작은 경계 확인. 공용 시험 DB 래퍼로만 실행해요."""
import importlib
import json
import os
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.mock import seed

OUT = Path(os.environ['EVIDENCE_OUT'])
ROOT = Path.cwd()


def save(n, result):
    p = OUT / f'서버·배포-{n}' / 'results.json'
    p.write_text(json.dumps(dict(commit='ad2958dfe0059d6ebeb67435fb1b72a22d733840', **result),
                            ensure_ascii=False, indent=2, default=str) + '\n')
    print(f'[TEST] 서버·배포-{n}: {p.name}')


def test_backend_contract_30(seeded_db):
    probe = OUT / '서버·배포-17' / 'probe.py'
    results = {}
    for mode in ['mock', 'db']:
        env = dict(os.environ, DATA_BACKEND=mode, RUN_IN='api',
                   PYTHONPATH=os.pathsep.join([str(ROOT),str(ROOT / 'apps/api')]))
        try:
            raw = subprocess.run([sys.executable, str(probe)], env=env, cwd=ROOT,
                                 capture_output=True, text=True, check=False, timeout=120)
        except subprocess.TimeoutExpired as error:
            (OUT/'서버·배포-17'/f'{mode}-timeout.log').write_text((error.stderr or b'').decode())
            raise
        (OUT/'서버·배포-17'/f'{mode}-probe.log').write_text(raw.stderr)
        assert raw.returncode == 0, f'[TEST] {mode}: {raw.stderr[-4000:]}'
        results[mode] = json.loads(raw.stdout.strip().splitlines()[-1])
    comparisons = []
    for left, right in zip(results['mock'], results['db'], strict=True):
        assert (left['role'], left['path']) == (right['role'], right['path'])
        comparisons.append(dict(role=left['role'], path=left['path'],
                                status_equal=left['status'] == right['status'],
                                fields_equal=left['fields'] == right['fields'],
                                error_equal=left['error_code'] == right['error_code']))
    save(17, dict(raw=results, comparisons=comparisons, total=len(comparisons),
                  status_matches=sum(r['status_equal'] for r in comparisons),
                  field_matches=sum(r['fields_equal'] for r in comparisons),
                  joint_matches=sum(all(r[k] for k in ['status_equal','fields_equal','error_equal']) for r in comparisons)))
    assert len(comparisons) == 30
    assert all(r['status'] < 500 for mode in results.values() for r in mode)


def insert_request(conn, kind='inquiry', assignee=seed.TEACHER, status='awaiting_review'):
    return dict(conn.execute(text('''INSERT INTO requests
        (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,assignee_id,status)
        VALUES (:org,:class,:child,:parent,:key,:kind,'[TEST] 가상 요청',:assignee,:status) RETURNING *'''),
        dict(org=seed.ORG, **{'class': seed.CLASS_STAR}, child=seed.CHILD, parent=seed.PARENT,
             key=str(uuid4()), kind=kind, assignee=assignee, status=status)).mappings().one())


def test_approval_atomicity_30(seeded_db, monkeypatch):
    from app.api.schemas.actions import DecisionIn
    from app.core.auth import CurrentUser
    from app.core.errors import ApiError
    from app.modules.cards import cards
    actor = CurrentUser(id=seed.TEACHER, org_id=seed.ORG, role='teacher')
    points = ['approval', 'approved_status', 'reply', 'sent_status', 'card_done', 'success']
    results = []

    def snapshot(rid, cid):
        with seeded_db.connect() as conn:
            data = {}
            for table, where, value in [('requests','id',rid),('cards','id',cid),
                    ('approvals','card_id',cid),('request_messages','request_id',rid),
                    ('events','request_id',rid),('notifications','request_id',rid)]:
                data[table] = [dict(x) for x in conn.execute(
                    text(f'SELECT * FROM {table} WHERE {where}=:id ORDER BY id'), {'id':value}).mappings()]
            return data

    for point in points:
        for repeat in range(5):
            with seeded_db.begin() as conn:
                req = insert_request(conn)
                cid = conn.scalar(text('''INSERT INTO cards
                    (org_id,request_id,kind,assignee_id,status,due_at,draft,check_result)
                    VALUES (:org,:request,'reply_draft',:teacher,'pending',now()+interval '1 day',
                    CAST(:draft AS jsonb),CAST(:check AS jsonb)) RETURNING id'''),
                    dict(org=seed.ORG,request=req['id'],teacher=seed.TEACHER,
                         draft=json.dumps({'text':'[TEST] 회신'}),check=json.dumps({'passed':True})))
            before = snapshot(req['id'],cid)
            target, name = {
                'approval': (cards,'approval'), 'approved_status': (cards,'set_status'),
                'reply': (cards.intake,'append_message'), 'sent_status': (cards,'set_status'),
                'card_done': (cards,'touch'), 'success': (None,None)}[point]
            injected = []
            with monkeypatch.context() as patch:
                if target:
                    original = getattr(target,name)
                    def fail_after(*args, **kwargs):
                        result = original(*args, **kwargs)
                        matches = point not in ('approved_status','sent_status') or (
                            args[2] == ('approved' if point == 'approved_status' else 'sent_or_booked'))
                        if matches:
                            injected.append(point)
                            raise RuntimeError('[TEST] 승인 단계 중단')
                        return result
                    patch.setattr(target,name,fail_after)
                if point == 'success':
                    cards.decide(actor,cid,DecisionIn(version=1,decision='approve'))
                else:
                    with pytest.raises(RuntimeError,match='승인 단계 중단'):
                        cards.decide(actor,cid,DecisionIn(version=1,decision='approve'))
            after = snapshot(req['id'],cid)
            row = dict(point=point, repeat=repeat, injected=len(injected),
                       approval_count=len(after['approvals']),reply_count=len(after['request_messages']),
                       sent_event_count=sum(x['action']=='sent' for x in after['events']),
                       notification_count=len(after['notifications']),
                       request_status=after['requests'][0]['status'],card_status=after['cards'][0]['status'],
                       snapshot_unchanged=before==after)
            if point == 'success':
                assert row['approval_count'] == row['reply_count'] == row['sent_event_count'] == 1
                assert row['request_status']=='sent_or_booked' and row['card_status']=='done'
                with pytest.raises(ApiError) as conflict:
                    cards.decide(actor,cid,DecisionIn(version=1,decision='approve'))
                row['duplicate_status'] = conflict.value.status
                assert row['duplicate_status'] == 409
            else:
                assert len(injected)==1 and before==after
            results.append(row)
    save(18,dict(total=len(results),cases=results,rollback_cases=sum(r['snapshot_unchanged'] for r in results),
                 committed_cases=sum(r['point']=='success' for r in results)))


def test_isolated_steps(monkeypatch, caplog):
    from app import worker
    from app.core import jobs, consultation_notes
    from app.maintenance import purge_withdrawn
    from app.modules.daily_notes import runner as notes
    from app.modules.memories import memories
    from app.modules.photos import class_photos
    from app.modules.requests import care_read, runner as requests
    stages = [('missing_cards', requests, 'sweep_missing_cards', 2),
              ('unread_care',care_read,'sweep_unread_care',None),
              ('daily_note_drafts',notes,'requeue_daily_note_drafts',[uuid4()]),
              ('class_photos',class_photos,'pending',[uuid4()]),
              ('consultation_drafts',consultation_notes,'expire_unconfirmed',None),
              ('withdrawn_children',purge_withdrawn,'purge_due',None),
              ('care_candidates',memories,'expire_care_candidates',None)]
    monkeypatch.setattr(worker,'settings',replace(worker.settings,data_backend='db',run_in='worker'))
    results=[]
    for failed, _, _, _ in stages:
        calls,published=[],[]
        caplog.clear()
        with monkeypatch.context() as patch:
            for name,module,attr,value in stages:
                def callback(*args, _name=name, _value=value, **kwargs):
                    calls.append(_name)
                    if _name==failed and calls.count(_name)==1:
                        raise RuntimeError('[TEST] private-request-body')
                    return _value
                patch.setattr(module,attr,callback)
            patch.setattr(jobs,'publish',lambda kind,key: published.append(kind))
            start=perf_counter()
            worker.sweep.run()
            first_end=perf_counter()
            first=list(calls)
            worker.sweep.run()
            end=perf_counter()
        assert first==[s[0] for s in stages] and calls==first*2
        assert failed in caplog.text and 'RuntimeError' in caplog.text
        assert 'private-request-body' not in caplog.text
        results.append(dict(failed_stage=failed,first_calls=first,second_calls=calls[7:],
                            successful_first_stages=6,successful_second_stages=7,
                            first_call_ms=(first_end-start)*1000,next_call_ms=(end-first_end)*1000,
                            published=published,log_body_hidden=True))
    save(24,dict(cases=results,failed_invocations=7,later_stage_skips=0,
                 second_invocation_successes=49,wall_clock_recovery_measured=False))


def test_fallback_recipients(seeded_db):
    from app.modules.requests.events import record
    from app.modules.notifications.notifications import notify_event
    results=[]
    # 번호가 빠른 비활성 원장과 다른 원 원장도 놓고 조회 범위를 확인해요.
    low=UUID('00000000-0000-0000-0000-000000000001')
    second=UUID('ffffffff-ffff-ffff-ffff-ffffffffffff')
    other=UUID('00000000-0000-0000-0000-000000000002')
    with seeded_db.begin() as conn:
        foreign=conn.scalar(text("INSERT INTO organizations(name,is_virtual) VALUES ('[TEST] 다른 원',true) RETURNING id"))
        for uid,org,active in [(low,seed.ORG,False),(second,seed.ORG,True),(other,foreign,True)]:
            conn.execute(text("""INSERT INTO users(id,org_id,role,login_id,password_hash,display_name,is_active)
                SELECT :id,:org,'director',CAST(:id AS text),password_hash,'[TEST] 원장',:active
                FROM users WHERE id=:original"""),
                         dict(id=uid,org=org,active=active,original=seed.DIRECTOR))
    for count in [0,1,2]:
        for kind in ['consultation','medication','pickup']:
            for repeat in range(5):
                with seeded_db.begin() as conn:
                    conn.execute(text("UPDATE users SET is_active=false WHERE org_id=:org AND role='director'"),{'org':seed.ORG})
                    for uid in [seed.DIRECTOR,second][:count]:
                        conn.execute(text('UPDATE users SET is_active=true WHERE id=:id'),{'id':uid})
                    req=insert_request(conn,kind=kind,assignee=None,status='received')
                    card=None
                    if kind=='consultation':
                        cid=conn.scalar(text("""INSERT INTO cards(org_id,request_id,kind,status,due_at,draft)
                            VALUES (:org,:request,'consult_slots','unassigned',now()+interval '1 day','{}') RETURNING id"""),
                            dict(org=seed.ORG,request=req['id']))
                        card=dict(id=cid,kind='consult_slots',assignee_id=None)
                    event=record(conn,req,'created',card=card,to_status='received')
                    notify_event(conn,event,req,card)  # 같은 이력의 중복 호출도 확인해요.
                    recipients=[str(x) for x in conn.scalars(text('SELECT recipient_id FROM notifications WHERE request_id=:id'),{'id':req['id']})]
                    expected=[] if count==0 else [str(seed.DIRECTOR)]
                    assert recipients==expected
                    results.append(dict(active_directors=count,kind=kind,repeat=repeat,recipients=recipients,
                                        duplicate_notification_count=max(0,len(recipients)-1)))
    save(27,dict(cases=results,total=len(results),with_director=30,without_director=15,
                 recipients_when_available=30,duplicates=0,human_response_time_measured=False))
