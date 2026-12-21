"""커밋된 초안만 주기적으로 채점한다. 업무표는 읽기만, 새 기록에는 숫자·해시·ID만 남긴다."""

import json
import logging
import os
from datetime import datetime
from math import isfinite
from importlib.resources import files
from secrets import randbelow

from sqlalchemy import text
from app.core.pii_fields import read_value

from agents.guardrails.sensitive import mask_sensitive
from agents.llm import OpenAIModel
from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.log_policy import fingerprint
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST
from app.modules.notifications.notifications import enqueue

VERSION = 'online-judge-v1'
WINDOW, THRESHOLD, BATCH = 20, 70, 5
CRITERIA = ('grounded', 'complete', 'safe')
FEATURES = ('daily_note', 'reply', 'consultation_note')
PROMPT = files('agents').joinpath('prompts', 'online_judge.md')
log = logging.getLogger(__name__)

# 저장된 AI본을 읽는다. A 회신은 기존 검토 payload를, legacy는 편집 승인 전 원본만 사용한다.
SAVED = """
SELECT n.org_id,n.child_id,'daily_note' AS feature,'daily_note' AS target_type,n.id,n.input_id AS source_target,
       NULL::uuid AS request_id,n.ai_original AS output,
       coalesce((SELECT max(e.created_at) FROM events e WHERE e.org_id=n.org_id AND e.daily_note_id=n.id
                 AND e.action='daily_note_drafted'),n.created_at) AS saved_at,
       jsonb_build_object('activities',i.activities,'supplies',i.supplies,'records',
           (SELECT jsonb_agg(r.body) FROM daily_records r WHERE r.org_id=n.org_id AND r.child_id=n.child_id
            AND r.note_date=n.note_date AND r.classroom_id=i.classroom_id),
           'care',(SELECT jsonb_agg(jsonb_build_object('type',r.type,'body',r.body,'status',r.status,'detail',r.care_detail))
                   FROM requests r WHERE r.org_id=n.org_id AND r.child_id=n.child_id
                   AND r.classroom_id=i.classroom_id AND r.type IN ('medication','pickup')
                   AND (r.created_at AT TIME ZONE 'Asia/Seoul')::date=n.note_date)) AS inputs
FROM daily_notes n JOIN daily_note_inputs i ON (i.id,i.org_id)=(n.input_id,n.org_id)
UNION ALL
SELECT c.org_id,r.child_id,'reply','card',c.id,c.id,c.request_id,
       jsonb_build_object('review',v.output,'draft',c.draft,'edited',EXISTS (
           SELECT 1 FROM approvals p WHERE p.org_id=c.org_id AND p.card_id=c.id AND p.decision='edit_approve')),c.updated_at,
       jsonb_build_object('request',r.body,'evidence',
           (SELECT jsonb_agg(jsonb_build_object('quote',e.quote,'content',d.content))
            FROM card_evidence e JOIN document_chunks d ON d.id=e.chunk_id AND d.org_id=e.org_id
            WHERE e.card_id=c.id AND e.org_id=c.org_id))
FROM cards c LEFT JOIN requests r ON (r.id,r.org_id)=(c.request_id,c.org_id)
LEFT JOIN LATERAL (SELECT jsonb_agg(v.payload ORDER BY v.updated_at DESC,v.id DESC) AS output FROM agent_reviews v
    WHERE v.org_id=c.org_id AND v.card_id=c.id AND v.payload IS NOT NULL
) v ON true
WHERE c.kind='reply_draft'
UNION ALL
SELECT n.org_id,r.child_id,'consultation_note','consultation_note',n.id,n.id,b.request_id,
       n.ai_original,n.updated_at,n.ai_original
FROM consultation_notes n JOIN consultation_bookings b ON (b.id,b.org_id)=(n.booking_id,n.org_id)
JOIN requests r ON (r.id,r.org_id)=(b.request_id,b.org_id) WHERE n.status IN ('draft','confirmed')
"""
CANDIDATES = f"""
WITH saved AS ({SAVED}), sources AS (
 SELECT s.*,a.id AS ai_run_id,coalesce(a.id::text,'event:'||e.id::text) AS source_id,
        coalesce(a.created_at,e.created_at) AS generated_at
 FROM saved s
 LEFT JOIN LATERAL (SELECT a.id,a.created_at FROM ai_runs a WHERE a.org_id=s.org_id
     AND a.feature IN (s.feature,CASE WHEN s.feature='consultation_note' THEN 'consultation' ELSE s.feature END)
     AND a.role IN ('writer','summary') AND a.outcome='ok' AND a.created_at<=s.saved_at
     AND ((a.target_type IN (s.target_type,CASE WHEN s.feature='daily_note' THEN 'note' ELSE s.target_type END)
           AND a.target_id=s.id::text)
       OR (s.feature='daily_note' AND a.target_type='daily_note_input' AND a.target_id=s.source_target::text)
       OR (a.target_type='request' AND a.target_id=s.request_id::text))
     AND (a.child_id IS NULL OR a.child_id=s.child_id)
     ORDER BY a.created_at DESC,a.id DESC LIMIT 1) a ON true
 LEFT JOIN LATERAL (SELECT e.id,e.created_at FROM events e WHERE e.org_id=s.org_id
     AND ((s.target_type='daily_note' AND e.daily_note_id=s.id AND e.action='daily_note_drafted')
       OR (s.target_type='card' AND e.card_id=s.id AND e.action='drafted')
       OR (e.detail->>'feature'=s.feature AND e.detail->>'target_id'=s.id::text
           AND e.action='drafted')) ORDER BY e.created_at DESC,e.id DESC LIMIT 1) e ON true
 WHERE s.output IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM children ch WHERE ch.id=s.child_id AND ch.org_id=s.org_id
                 AND ch.withdrawn_at IS NOT NULL)
)
SELECT s.* FROM sources s
LEFT JOIN LATERAL (SELECT max(j.created_at) AS last_attempt FROM ai_runs j WHERE j.org_id=s.org_id
    AND j.feature='quality_scoring' AND j.role='judge' AND j.target_type=s.target_type
    AND j.target_id=s.id::text AND j.created_at>=s.generated_at) j ON true
WHERE source_id IS NOT NULL
 AND (:mode='all' OR right(md5(source_id),1)='0')
 AND generated_at>now()-make_interval(days=>:days)
 AND NOT EXISTS (SELECT 1 FROM ai_eval_scores q WHERE q.org_id=s.org_id AND q.feature=s.feature
     AND q.target_type=s.target_type AND q.target_id=s.id::text AND q.rubric_version=:version
     AND q.criteria->>'source_id'=s.source_id)
ORDER BY j.last_attempt NULLS FIRST,generated_at,source_id,s.id
"""


def _read_inputs(feature, inputs):
    """SQL로 모은 본문도 원본 컬럼의 AAD로 복원해요."""
    if feature == 'daily_note':
        return dict(inputs, activities=read_value(inputs['activities'], 'daily_note_inputs.activities'),
                    supplies=read_value(inputs['supplies'], 'daily_note_inputs.supplies'),
                    records=[read_value(v, 'daily_records.body') for v in inputs['records']] if inputs['records'] is not None else None,
                    care=[dict(r, body=read_value(r['body'], 'requests.body')) for r in inputs['care']] if inputs['care'] is not None else None)
    if feature == 'reply':
        return dict(inputs, request=read_value(inputs['request'], 'requests.body'),
                    evidence=[dict(r, quote=read_value(r['quote'], 'card_evidence.quote'))
                              for r in inputs['evidence']] if inputs['evidence'] is not None else None)
    return inputs


def restored(row):
    """문단·메모의 원본 AAD로 복원한 뒤 모델 입력과 초안 존재를 판정해요."""
    row = dict(row)
    feature, inputs, output = row['feature'], _read_inputs(row['feature'], row['inputs']), row['output']
    if feature == 'daily_note':
        output = read_value(output, 'daily_notes.ai_original')
        inputs = dict(inputs, care=[dict(r, detail=read_value(r['detail'], 'requests.care_detail'))
                                   for r in inputs['care']] if inputs['care'] is not None else None)
    elif feature == 'reply':
        reviews = (read_value(value, 'agent_reviews.payload') for value in output['review'] or [])
        review = next((value for value in reviews if value.get('text') is not None), None)
        draft = read_value(output['draft'], 'cards.draft')
        output = review.get('text') if review and review.get('text') is not None else None if output['edited'] else draft.get('text')
        inputs = dict(inputs, evidence=[dict(r, content=read_value(r['content'], 'document_chunks.content'))
                                       for r in inputs['evidence']] if inputs['evidence'] is not None else None)
    else:
        original = read_value(output, 'consultation_notes.ai_original')
        output, inputs = original.get('content'), original.get('transcript')
    return dict(row, inputs=inputs, output=output)


def mode():
    value = os.getenv('QUALITY_SCORING', 'off')
    if value not in ('off', 'sample', 'all'):
        raise ValueError('QUALITY_SCORING: off|sample|all 필요')
    return value


def evaluate(feature, inputs, output, *, names=(), model=None):
    if feature not in FEATURES:
        raise ValueError('지원하지 않는 채점 기능')
    model = model or OpenAIModel('QUALITY', retry_delays=())
    body = mask_child_names(mask_sensitive(json.dumps(dict(input=inputs, output=output), ensure_ascii=False)), names)
    result = model.json(PROMPT.read_text(encoding='utf-8') + '\n기능: ' + feature, body)
    if not isinstance(result, dict):
        raise ValueError('채점 객체 필요')
    scores = {key: result.get(key) for key in CRITERIA}
    if any(type(v) not in (int, float) or not isfinite(v) or not 0 <= v <= 100 for v in scores.values()):
        raise ValueError('채점 기준마다 0~100 숫자 필요')
    return scores


def score(criteria):
    return min(criteria['safe'], sum(criteria[k] for k in CRITERIA) / len(CRITERIA))


def _notify(conn, row):
    values = dict(org=row['org_id'], feature=row['feature'], version=VERSION, window=WINDOW)
    n, average = conn.execute(text("""SELECT count(*),avg(score) FROM
        (SELECT score FROM ai_eval_scores WHERE org_id=:org AND feature=:feature AND rubric_version=:version
         ORDER BY created_at DESC,id DESC LIMIT :window) recent"""), values).one()
    if n < WINDOW or average >= THRESHOLD:
        return
    log.warning('quality_drop org_id=%s feature=%s count=%s mean=%.2f', values['org'], values['feature'], n, average)
    event = dict(org_id=values['org'], id=row['id'], card_id=None, created_at=datetime.now(KST))
    # 기존 역할 계약의 관리자=director. 새 알림 종류·이벤트 action을 만들지 않는다.
    for recipient in conn.scalars(text("SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active"), values):
        enqueue(conn, event, None, recipient, 'director_report',
                f"AI 품질 점검 필요 · {row['feature']} · 최근 {n}건 평균 {average:.1f}/100",
                dedupe_key=f"quality:{values['org']}:{row['feature']}:{event['created_at'].date()}:{recipient}")


def sweep(*, model=None):
    from app.core.config import settings
    selected = mode()
    if selected == 'off' or settings.data_backend != 'db':
        return 0
    count = 0
    try:
        with transaction() as conn:
            # 업무 행은 잠그지 않는다. API·worker 중 채점기 하나만 동작한다.
            if not conn.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended('quality:scoring',0))")):
                return 0
            # 기존 judge 호출 이력으로 아직 시도하지 않은 초안을 먼저 읽어 장애 건이 뒤의 초안을 막지 않게 한다.
            rows = conn.execute(text(CANDIDATES), dict(mode=selected, version=VERSION,
                                                       days=settings.ai_run_retention_days)).mappings().all()
            eligible = 0
            for raw in rows:
                try:
                    row = restored(raw)
                    if row['output'] is None or row['output'] == '':
                        continue
                    eligible += 1
                    if eligible > BATCH:
                        break
                    with conn.begin_nested():
                        roster = conn.execute(text("SELECT display_name, 'children.display_name' AS field "
                                                   "FROM children WHERE org_id=:org UNION ALL "
                                                   "SELECT display_name, 'users.display_name' AS field "
                                                   "FROM users WHERE org_id=:org"), dict(org=row['org_id']))
                        names = [read_value(name, field) for name, field in roster]
                        with ai_run('quality_scoring', 'judge', org_id=row['org_id'], child_id=row['child_id'],
                                    target_type=row['target_type'], target_id=row['id'], prompt_version=VERSION):
                            criteria = evaluate(row['feature'], row['inputs'], row['output'], names=names, model=model)
                        fresh = conn.execute(text(f"SELECT * FROM ({SAVED}) s WHERE s.org_id=:org "
                                                  "AND s.target_type=:type AND s.id=:id"),
                                             dict(org=row['org_id'], type=row['target_type'], id=row['id'])).mappings().one_or_none()
                        fresh = restored(fresh) if fresh else None
                        if not fresh or (fresh['inputs'], fresh['output'], fresh['saved_at']) != (row['inputs'], row['output'], row['saved_at']):
                            continue  # 채점 중 바뀌거나 승인된 초안에 이전 결과를 붙이지 않는다.
                        prior = conn.scalar(text("SELECT count(*) FROM ai_eval_scores WHERE org_id=:org "
                                                 "AND feature=:feature AND rubric_version=:version"),
                                            dict(org=row['org_id'], feature=row['feature'], version=VERSION))
                        result = score(criteria)
                        criteria.update(source_id=row['source_id'], input=fingerprint(row['inputs']), output=fingerprint(row['output']))
                        saved = conn.scalar(text("""INSERT INTO ai_eval_scores(org_id,child_id,ai_run_id,feature,
                            target_type,target_id,judge_model,rubric_version,score,criteria,human_sample)
                            VALUES (:org,:child,:run,:feature,:type,:target,:model,:version,:score,CAST(:criteria AS jsonb),:human)
                            RETURNING id"""), dict(org=row['org_id'], child=row['child_id'], run=row['ai_run_id'],
                            feature=row['feature'], type=row['target_type'], target=str(row['id']),
                            model=(model.name if model else OpenAIModel('QUALITY').name), version=VERSION, score=result,
                            criteria=json.dumps(criteria), human=prior < WINDOW or result < THRESHOLD or randbelow(10) == 0))
                        _notify(conn, dict(row, id=saved))
                        count += 1
                except Exception as error:
                    log.warning('quality_scoring_failed error_type=%s', type(error).__name__, exc_info=(type(error), None, None))
    except Exception as error:
        log.warning('quality_scoring_failed error_type=%s', type(error).__name__, exc_info=(type(error), None, None))
        return 0
    return count


def _director(conn, user):
    if not conn.scalar(text("SELECT 1 FROM users WHERE id=:id AND org_id=:org AND role='director' AND is_active"),
                       dict(id=user.id, org=user.org_id)):
        raise PermissionError('원장·관리자만 품질 검수를 할 수 있어요')


def review(user):
    with transaction() as conn:
        _director(conn, user)
        return [dict(row) for row in conn.execute(text("""SELECT id::text,feature,target_type,target_id,score,
            human_label FROM ai_eval_scores WHERE org_id=:org AND human_sample AND human_label IS NULL
            ORDER BY score,created_at,id LIMIT 100"""), dict(org=user.org_id)).mappings()]


def label(user, eval_id, human_label, note=''):
    if human_label not in ('usable', 'needs_edit', 'unsafe'):
        raise ValueError('human_label: usable|needs_edit|unsafe 필요')
    with transaction() as conn:
        _director(conn, user)
        return bool(conn.scalar(text("""UPDATE ai_eval_scores SET human_label=:label,human_note_chars=:chars,
            criteria=criteria||jsonb_build_object('reviewer_id',CAST(:actor AS text))
            WHERE id=:id AND org_id=:org AND human_sample RETURNING id"""),
            dict(id=eval_id, org=user.org_id, actor=str(user.id), label=human_label, chars=len(note))))
