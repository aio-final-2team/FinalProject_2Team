"""[TEST] 공용 시험 DB 래퍼에서만 실행하는 화면 결정의 작은 비교예요."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from app.mock import seed

OUT = Path(os.environ['EVIDENCE_OUT'])


def save(n, **result):
    path = OUT / f'화면-{n}' / 'results.json'
    path.write_text(json.dumps(dict(commit='ad2958dfe0059d6ebeb67435fb1b72a22d733840',
                                    **result), ensure_ascii=False, indent=2, default=str) + '\n')
    print(f'[TEST] 화면-{n} 결과 저장')


def test_directory_20_50(seeded_db):
    from app.modules.accounts import onboarding
    rows = []
    for count in (19, 20, 21, 50):
        prefix = f'[TEST] 같은이름{count}-'
        with seeded_db.begin() as conn:
            for i in range(count):
                conn.execute(text('''INSERT INTO org_directory
                    (source,source_code,name,kind,region) VALUES
                    ('virtual',:code,:name,'daycare',:region)'''),
                    dict(code=str(uuid4()), name=f'{prefix}{i:03}', region=f'[TEST] 지역{i%5}'))
        for limit in (20, 50):
            found = onboarding.directory(prefix, '', limit)
            narrowed = onboarding.directory(prefix, '[TEST] 지역4', limit)
            case = dict(count=count, limit=limit, returned=len(found),
                        ids=[str(r['id']) for r in found], names=[r['name'] for r in found],
                        omitted=count-len(found), last_target_present=any(r['name']==f'{prefix}{count-1:03}' for r in found),
                        region4_returned=len(narrowed))
            assert len(found) == min(count, limit)
            rows.append(case)
    # 50건 비교는 내부 저장소 함수만 바꿔 부르며, 공개 경로 상한은 유지해요.
    from app.api.routes.onboarding import directory
    import inspect
    limit = inspect.signature(directory).parameters['limit'].default
    upper = next(m.le for m in limit.metadata if hasattr(m, 'le'))
    assert limit.default == upper == 20
    save(6, cases=rows, route_default=limit.default, route_max=upper,
         limitations=['가상 이름·지역의 분포예요', '50건은 내부 함수 비교예요', '실제 원 포함률과 화면 시간은 재지 않았어요'])


def test_overview_suite_diversity(seeded_db):
    from app.core.auth import CurrentUser
    from app.modules.cards import card_views
    cases = []
    for pattern in ('balanced', 'burst'):
        inserted = []
        with seeded_db.begin() as conn:
            conn.execute(text('DELETE FROM eval_runs'))
            for i in range(30):
                suite = ('bfcl','team30','service')[i%3] if pattern=='balanced' else (('bfcl','team30')[i%2] if i<10 else 'service')
                row = dict(conn.execute(text('''INSERT INTO eval_runs
                    (suite,requested_model,returned_model,started_at,total,passed) VALUES
                    (:suite,'[TEST] model','[TEST] model',:at,10,8) RETURNING id,suite,started_at'''),
                    dict(suite=suite,at=datetime(2026,12,1,tzinfo=timezone.utc)+timedelta(minutes=i))).mappings().one())
                inserted.append(row)
        actor=CurrentUser(id=seed.DIRECTOR,org_id=seed.ORG,role='director')
        actual = card_views.overview(actor)['eval']
        with seeded_db.connect() as conn:
            alternative = [dict(r) for r in conn.execute(text('''SELECT DISTINCT ON (suite)
                id,suite,started_at FROM eval_runs ORDER BY suite,started_at DESC,id DESC''')).mappings()]
        assert len(actual)==20
        assert [r['suite'] for r in actual] == [r['suite'] for r in inserted[-20:][::-1]]
        cases.append(dict(pattern=pattern, total_records=30, current=actual,
                          current_suites=sorted({r['suite'] for r in actual}),
                          alternative=alternative, alternative_suites=sorted({r['suite'] for r in alternative})))
    save(7,cases=cases,limitations=['평가 시작 시각과 종류를 직접 배치했어요', '실제 실행 빈도와 사용자의 발견 시간은 재지 않았어요'])


def test_missed_cap_and_cache(seeded_db,monkeypatch):
    from app.core import missed as rules
    from app.core.auth import CurrentUser
    from app.modules.feed import missed
    actor=CurrentUser(id=seed.PARENT,org_id=seed.ORG,role='parent')
    captured=[]
    class Model:
        def __init__(self,*args,**kwargs):
            assert kwargs == {'retry_delays':()}
        def json(self,prompt,payload):
            captured.append(json.loads(payload)['posts'])
            return {'summary':['[TEST] 첫 줄','[TEST] 둘째 줄','[TEST] 셋째 줄']}
    monkeypatch.setattr(rules,'OpenAIModel',Model)
    cases=[]
    for count in (51,100):
        with seeded_db.begin() as conn:
            conn.execute(text('DELETE FROM class_missed_reads'))
            conn.execute(text('UPDATE feed_posts SET deleted_at=clock_timestamp()'))
            ids=[]
            for i in range(count):
                pid=uuid4(); ids.append(str(pid))
                conn.execute(text('''INSERT INTO feed_posts
                    (id,org_id,lane,classroom_id,author_id,body,status,created_at)
                    VALUES (:id,:org,'class',:class,:author,:body,'published',:at)'''),
                    dict(id=pid,org=seed.ORG,**{'class':seed.CLASS_STAR},author=seed.PARENT,
                         body=f'[TEST] 글 {i}' + (' 중요 공지' if i in (0,count//2,count-1) else ''),
                         at=datetime(2026,12,1,tzinfo=timezone.utc)+timedelta(minutes=i)))
        important={ids[i] for i in (0,count//2,count-1)}
        for cap in (20,50,count):
            monkeypatch.setattr(rules,'POST_LIMIT',cap)
            with seeded_db.begin() as conn:
                conn.execute(text('UPDATE class_missed_reads SET cache_key=\'\',summary=NULL'))
            before=len(captured)
            first=missed.listing(actor,seed.CLASS_STAR)
            selected=captured[-1]
            second=missed.listing(actor,seed.CLASS_STAR)
            chosen={p['id'] for p in selected}
            assert [p['id'] for p in selected] == ids[-cap:]
            assert first==second and len(captured)==before+1
            cases.append(dict(unread_count=count,cap=cap,selected_count=len(selected),
                              selected_ids=[p['id'] for p in selected],post_count=first['post_count'],
                              marked_important=sorted(important),outside_input=sorted(important-chosen),
                              outside_input_count=len(important-chosen),calls_for_two_reads=len(captured)-before))
    monkeypatch.setattr(rules,'POST_LIMIT',50)
    with seeded_db.begin() as conn:
        conn.execute(text('UPDATE class_missed_reads SET cache_key=\'\',summary=NULL'))
    def fail(*args):
        raise RuntimeError('[TEST] 요약 실패')
    monkeypatch.setattr(Model,'json',fail)
    failed=missed.listing(actor,seed.CLASS_STAR)
    assert failed['status']=='summary_failed' and failed['summary']==[] and failed['post_count']==50
    save(10,cases=cases,failure=failed,limitations=['중요 공지 위치를 직접 배치했어요', '입력에서 빠진 공지만 셌어요', '모델 의미 요약의 누락률과 실제 일정 충돌은 재지 않았어요'])
