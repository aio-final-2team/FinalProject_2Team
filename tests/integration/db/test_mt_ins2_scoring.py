"""[TEST] 저장된 초안 → 비동기 채점 → 원장 알림·사람 검수. 실제 모델은 대역."""
import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_write
from app.core.pii_fields import pii_json, read_value


from app.core import config
from app.mock import seed

PRIVATE = '[TEST] 가온의 비공개 놀이 기록 010-1234-5678'


@pytest.fixture(autouse=True)
def recorded_rows_never_contain_body(seeded_db):
    yield
    with seeded_db.connect() as conn:
        for table in ('ai_eval_scores', 'ai_runs', 'access_logs', 'events', 'notifications'):
            assert PRIVATE not in str(conn.execute(text(f'SELECT * FROM {table}')).all())


def saved_reply(conn, *, run=True, org=seed.ORG, output=PRIVATE):
    args = dict(org=org, parent=seed.PARENT, room=seed.CLASS_STAR, child=seed.CHILD, key=str(uuid4()))
    rid = conn.scalar(pii_json("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
        VALUES (:org,:room,:child,:parent,:key,'inquiry',:_pii_body) RETURNING id""", writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': '[TEST] 문의 010-1234-5678'}), args)
    cid = conn.scalar(pii_json("""INSERT INTO cards(org_id,request_id,kind,draft)
        VALUES (:org,:rid,'reply_draft',CAST(:draft AS jsonb)) RETURNING id""", writes={'draft': 'cards.draft'}),
        dict(args, rid=rid, draft=json.dumps(dict(text=output))))
    if run:
        source = conn.scalar(text("""INSERT INTO ai_runs(org_id,child_id,feature,role,model,outcome,target_type,target_id)
            VALUES (:org,:child,'reply','writer','test','ok','card',:target) RETURNING id"""), dict(args, target=str(cid)))
    else:
        source = event_write(conn, """INSERT INTO events(org_id,request_id,card_id,actor_type,action,detail,secure_detail)
            VALUES (:org,:rid,:cid,'agent','drafted',CAST(:detail AS jsonb),:secure_detail) RETURNING id""", dict(dict(args, rid=rid, cid=cid), detail='{"feature":"reply"}')).scalar()
    return cid, source


class JudgeModel:
    name = 'test-judge'
    def __init__(self, score=40):
        self.calls, self.score = [], score
    def json(self, system, user):
        assert PRIVATE not in user and '010-1234-5678' not in user
        self.calls.append(json.loads(user))
        return dict(grounded=self.score, complete=self.score, safe=self.score, reason=PRIVATE)


@pytest.mark.parametrize('design', ['legacy', 'a'])
@pytest.mark.parametrize('run', [True, False])
def test_saved_reply_is_scored_once_and_labelled(seeded_db, monkeypatch, design, run):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design=design))
    with seeded_db.begin() as c:
        target, source = saved_reply(c, run=run)
    model = JudgeModel()
    assert judge.sweep(model=model) == 1
    assert judge.sweep(model=model) == 0
    assert len(model.calls) == 1
    with seeded_db.connect() as c:
        row = c.execute(text('SELECT * FROM ai_eval_scores')).mappings().one()
        assert (row.score, row.human_sample, row.target_id) == (40, True, str(target))
        assert row.ai_run_id == (source if run else None)
        assert PRIVATE not in str(row) and '010-1234-5678' not in str(row)
        assert read_value(c.scalar(text('SELECT draft FROM cards WHERE id=:id'), dict(id=target)), 'cards.draft')['text'] == PRIVATE
    director = SimpleNamespace(id=seed.DIRECTOR, org_id=seed.ORG, role='director', is_active=True)
    teacher = SimpleNamespace(id=seed.TEACHER, org_id=seed.ORG, role='teacher', is_active=True)
    with pytest.raises(PermissionError):
        judge.review(teacher)
    assert judge.review(director)[0]['id'] == str(row.id)
    assert judge.label(director, row.id, 'needs_edit', PRIVATE)
    with seeded_db.connect() as c:
        labelled = c.execute(text('SELECT human_label,human_note_chars FROM ai_eval_scores')).one()
        assert labelled == ('needs_edit', len(PRIVATE))
        assert PRIVATE not in str(c.execute(text('SELECT * FROM ai_eval_scores')).all())
    with pytest.raises(ValueError):
        judge.label(director, row.id, PRIVATE)


def test_drop_notifies_once_and_failure_does_not_change_draft(seeded_db, monkeypatch, caplog):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        for _ in range(judge.WINDOW):
            c.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,rubric_version,score)
                VALUES (:org,'reply','card','test','test',:version,95)"""), dict(org=seed.ORG, version=judge.VERSION))
        target, _ = saved_reply(c)
    assert judge.sweep(model=JudgeModel(0)) == 1
    # 문턱을 넘을 만큼 낮은 표본을 더 쌓아요.
    for _ in range(judge.WINDOW):
        with seeded_db.begin() as c:
            saved_reply(c)
        judge.sweep(model=JudgeModel(0))
    with seeded_db.connect() as c:
        notices = c.execute(pii_json("SELECT * FROM notifications WHERE dedupe_key LIKE 'quality:%'", reads=('notifications.title', 'notifications.body'))).mappings().all()
        assert len(notices) == 1 and notices[0].recipient_id == seed.DIRECTOR
        assert PRIVATE not in str(notices)
    assert 'quality_drop' in caplog.text and PRIVATE not in caplog.text
    with seeded_db.begin() as c:
        saved_reply(c)
    class Failure(JudgeModel):
        def json(self, *args):
            raise TimeoutError(PRIVATE)
    assert judge.sweep(model=Failure()) == 0
    assert PRIVATE not in caplog.text
    with seeded_db.connect() as c:
        assert read_value(c.scalar(text('SELECT draft FROM cards WHERE id=:id'), dict(id=target)), 'cards.draft')['text'] == PRIVATE


def test_daily_and_consultation_originals_and_cross_org(seeded_db, monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    args = dict(org=seed.ORG, child=seed.CHILD, room=seed.CLASS_STAR, teacher=seed.TEACHER,
                original=json.dumps(dict(text=PRIVATE)))
    with seeded_db.begin() as c:
        batch = c.scalar(pii_json("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,activities)
            VALUES (:org,:room,current_date,:teacher,:_pii_activities) RETURNING id""", writes={'_pii_activities': 'daily_note_inputs.activities'}, defaults={'_pii_activities': '[TEST] 블록 놀이'}), args)
        note = c.scalar(pii_json("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,ai_original,content)
            VALUES (:org,:batch,:child,current_date,CAST(:original AS jsonb),CAST(:_pii_content AS jsonb)) RETURNING id""", writes={'original': 'daily_notes.ai_original', '_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"text":"[TEST] edited"}'}), dict(args,batch=batch))
        c.execute(text("""INSERT INTO ai_runs(org_id,child_id,feature,role,model,outcome,target_type,target_id)
            VALUES (:org,:child,'daily_note','writer','test','ok','daily_note_input',:target)"""), dict(args,target=str(batch)))
        request = c.scalar(pii_json("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
            VALUES (:org,:room,:child,:parent,:key,'consultation',:_pii_body) RETURNING id""", writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': '[TEST] 상담'}),
            dict(args,parent=seed.PARENT,key=str(uuid4())))
        booking = c.scalar(text("""INSERT INTO consultation_bookings(org_id,request_id,teacher_id,room_id,period,confirmed_by)
            SELECT :org,:request,:teacher,id,tstzrange(now()+interval '2 days',now()+interval '2 days 30 minutes'),:teacher
            FROM rooms WHERE org_id=:org LIMIT 1 RETURNING id"""), dict(args,request=request))
        consultation = c.scalar(pii_json("""INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path,status,ai_original,content)
            VALUES (:org,:booking,:teacher,'test.wav','draft',CAST(:original AS jsonb),CAST(:_pii_content AS jsonb)) RETURNING id""", writes={'original': 'consultation_notes.ai_original', '_pii_content': 'consultation_notes.content'}, defaults={'_pii_content': '{"summary":"[TEST] edited"}'}),
            dict(args,booking=booking,original=json.dumps(dict(transcript='[TEST] 가상 상담',content=dict(summary=PRIVATE)))))
        c.execute(text("""INSERT INTO ai_runs(org_id,feature,role,model,outcome,target_type,target_id)
            VALUES (:org,'consultation_note','summary','test','ok','consultation_note',:target)"""), dict(args,target=str(consultation)))
        other = c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        # 다른 원의 같은 대상 ID 로그가 있어도 채점 입력으로 쓰지 않는다.
        c.execute(text("""INSERT INTO ai_runs(org_id,feature,role,model,outcome,target_type,target_id)
            VALUES (:org,'daily_note','writer','test','ok','daily_note',:target)"""), dict(org=other,target=str(note)))
    model = JudgeModel(95)
    assert judge.sweep(model=model) == 2
    assert len(model.calls) == 2 and all('edited' not in str(v) for v in model.calls)
    with seeded_db.connect() as c:
        rows = c.execute(text('SELECT * FROM ai_eval_scores ORDER BY feature')).mappings().all()
        assert {r.feature for r in rows} == {'daily_note','consultation_note'}
        assert all(r.org_id == seed.ORG and r.child_id for r in rows)
        assert PRIVATE not in str(rows)
    director_other = SimpleNamespace(id=seed.DIRECTOR, org_id=other)
    with pytest.raises(PermissionError):
        judge.review(director_other)


def test_sample_stays_sampled_and_lock_prevents_duplicate(seeded_db, monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'sample')
    with seeded_db.begin() as c:
        targets = [saved_reply(c) for _ in range(40)]
        expected = c.scalar(text("SELECT count(*) FROM ai_runs WHERE right(md5(id::text),1)='0'"))
    model = JudgeModel(95)
    for _ in range(10):
        judge.sweep(model=model)
    assert len(model.calls) == expected
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        c.scalar(text("SELECT pg_advisory_xact_lock(hashtextextended('quality:scoring',0))"))
        assert judge.sweep(model=model) == 0
    assert judge.sweep(model=model) == min(judge.BATCH, len(targets)-expected)


def test_changed_output_is_not_scored_and_later_recovers(seeded_db, monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        target, _ = saved_reply(c)
    class Change(JudgeModel):
        def json(self, *args):
            with seeded_db.begin() as c:
                c.execute(pii_json('UPDATE cards SET draft=CAST(:_pii_draft AS jsonb) WHERE id=:id', writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"text":"[TEST] changed"}'}), dict(id=target))
            return super().json(*args)
    assert judge.sweep(model=Change()) == 0
    assert judge.sweep(model=JudgeModel(90)) == 1


def test_call_before_commit_does_not_consume_previous_saved_output(seeded_db, monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        target, _ = saved_reply(c)
    model = JudgeModel(90)
    assert judge.sweep(model=model) == 1
    with seeded_db.begin() as c:
        c.execute(text("""INSERT INTO ai_runs(org_id,child_id,feature,role,model,outcome,target_type,target_id)
            VALUES (:org,:child,'reply','writer','test','ok','card',:target)"""),
            dict(org=seed.ORG,child=seed.CHILD,target=str(target)))
    # 새 AI 호출 로그가 먼저 커밋돼도 아직 이전 초안인 동안에는 소비하지 않는다.
    assert judge.sweep(model=model) == 0
    with seeded_db.begin() as c:
        c.execute(pii_json("""UPDATE cards SET draft=CAST(:_pii_draft AS jsonb),updated_at=clock_timestamp()
             WHERE id=:id""", writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"text":"[TEST] 새 초안"}'}), dict(id=target))
    assert judge.sweep(model=model) == 1
    assert model.calls[-1]['output'] == '[TEST] 새 초안'


def test_human_samples_cover_early_low_and_random_with_low_first(seeded_db, monkeypatch):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        for _ in range(judge.WINDOW):
            c.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,rubric_version,score)
                VALUES (:org,'reply','card','prior','test',:version,95)"""), dict(org=seed.ORG,version=judge.VERSION))
        ordinary, _ = saved_reply(c)
    monkeypatch.setattr(judge,'randbelow',lambda n: 1)
    assert judge.sweep(model=JudgeModel(95)) == 1
    with seeded_db.begin() as c:
        random_target, _ = saved_reply(c)
    monkeypatch.setattr(judge,'randbelow',lambda n: 0)
    assert judge.sweep(model=JudgeModel(90)) == 1
    with seeded_db.begin() as c:
        low, _ = saved_reply(c)
    monkeypatch.setattr(judge,'randbelow',lambda n: 1)
    assert judge.sweep(model=JudgeModel(30)) == 1
    director = SimpleNamespace(id=seed.DIRECTOR,org_id=seed.ORG)
    waiting = judge.review(director)
    assert [row['target_id'] for row in waiting] == [str(low),str(random_target)]
    with seeded_db.connect() as c:
        assert not c.scalar(text('SELECT human_sample FROM ai_eval_scores WHERE target_id=:id'),dict(id=str(ordinary)))


def test_failed_batch_does_not_starve_untried_saved_output(seeded_db, monkeypatch):
    from app.core import ai_runs, online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        for _ in range(judge.BATCH):
            saved_reply(c,output='[TEST] failing')
    with seeded_db.begin() as c:
        good, _ = saved_reply(c,output='[TEST] good')
    class Instrumented(JudgeModel):
        def json(self, system, user):
            failed = json.loads(user)['output'] == '[TEST] failing'
            # 실제 OpenAIModel이 성공·실패 뒤 남기는 공통 메타데이터를 재현해요.
            ai_runs.record(model=self.name,outcome='failed' if failed else 'ok',
                           error_type='TimeoutError' if failed else None)
            if failed:
                raise TimeoutError(PRIVATE)
            return super().json(system,user)
    model = Instrumented(95)
    assert judge.sweep(model=model) == 0
    assert judge.sweep(model=model) == 1
    with seeded_db.connect() as c:
        assert c.scalar(text('SELECT target_id FROM ai_eval_scores')) == str(good)


@pytest.mark.parametrize('edited,retained', [(False,False),(True,False),(True,True)])
def test_sent_reply_uses_retained_ai_original_not_teacher_copy(seeded_db, monkeypatch, edited, retained):
    from app.core import online_judge as judge
    monkeypatch.setenv('QUALITY_SCORING', 'all')
    with seeded_db.begin() as c:
        target, _ = saved_reply(c)
        args = dict(org=seed.ORG,target=target,teacher=seed.TEACHER,room=seed.CLASS_STAR,incident=uuid4())
        if retained:
            dispatch = c.scalar(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,
                source_kind,source_id,classroom_id,trace_id) VALUES (:org,:incident,1,0,'inquiry','reply','request',
                CAST(:target AS text),:room,'test') RETURNING id"""),args)
            c.execute(pii_json("""INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,
                role,kind,purpose,card_id,payload) VALUES (:org,:dispatch,:incident,1,0,:room,'reply','reply_draft',
                'inquiry',:target,CAST(:payload AS jsonb))""", writes={'payload': 'agent_reviews.payload'}),dict(args,dispatch=dispatch,payload=json.dumps(dict(text=PRIVATE))))
        if edited:
            c.execute(text("""INSERT INTO approvals(org_id,card_id,card_version,decided_by,decision)
                VALUES (:org,:target,1,:teacher,'edit_approve')"""),args)
            c.execute(pii_json('UPDATE cards SET draft=CAST(:_pii_draft AS jsonb) WHERE id=:target', writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"text":"[TEST] teacher copy"}'}),args)
        c.execute(text("UPDATE cards SET status='done',updated_at=clock_timestamp() WHERE id=:target"),args)
    model = JudgeModel(95)
    assert judge.sweep(model=model) == int(not edited or retained)
    if model.calls:
        assert model.calls[0]['output'] != '[TEST] teacher copy'
