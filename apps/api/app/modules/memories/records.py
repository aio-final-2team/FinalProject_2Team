"""기억의 입력·폐기 기록. 본문은 업무 표에만 두고 ID·수량·코드만 남겨요."""
import logging
import json
from contextvars import ContextVar
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from functools import wraps
from uuid import UUID

from sqlalchemy import text

from app.core.pii_fields import pii_text, event_query, event_params
from sqlalchemy.exc import SQLAlchemyError

from app.core.ai_runs import ai_run, note_used
from app.core.constants import CARE_NOTE_CATEGORIES
from app.core.log_policy import RECORD_ONLY, best_effort, edit_metrics, fingerprint
from app.core.schedule import KST
from app.modules.requests.events import record

log = logging.getLogger(__name__)
_search = ContextVar("memory_answer_search", default=None)
_sources = ContextVar("memory_sources", default=None)


def read_memories(rows, *, care=False, tone_count=None, child_id=None, query="", prompt_limits=False):
    rows = [dict(r) for r in rows]
    if care:
        from app.core.memory_rules import prioritized_child_notes
        rows = prioritized_child_notes([(r['kind'],r['content'],r['category'],r['id']) for r in rows],
                                       include_ids=True, query=query, prompt_limits=prompt_limits)
    if (sources := _sources.get()) is not None:
        sources[str(child_id)] = tuple(r["id"] for r in rows)
    memory_usage(rows, tone_count)
    return [{k: v for k, v in r.items() if k != 'id' and (k != 'category' or v in CARE_NOTE_CATEGORIES)} for r in rows]


@best_effort
def memory_usage(rows, tone_count=None):
    note_used(memory_ids=[r['id'] for r in rows])
    counts = Counter(r['kind'] for r in rows)
    log.info('tone_count=%d preference_count=%d', counts['tone'] if tone_count is None else tone_count, counts['preference'])
    for category in dict.fromkeys(r.get('category') or 'general' for r in rows if r['kind']=='care_note'):
        selected = [r for r in rows if (r.get('category') or 'general') == category]
        log.info('category_code=%s selected_count=%d chars=%d',
                 category if category in CARE_NOTE_CATEGORIES else 'general', len(selected), sum(len(r['content']) for r in selected))


def read_rules(rows):
    rows = [dict(r) for r in rows]
    note_used(rule_ids=[r['id'] for r in rows])
    return rows


def deleted(conn, row, reason, user=None):
    now = datetime.now(KST)
    record(conn, None, 'memory_deleted', card=dict(org_id=row['org_id'], id=None, kind=None),
           actor_type='user' if user else 'system', actor_id=user.id if user else None,
           kind=row['kind'], reason_code=reason, age_days=max(0, (now-row['created_at']).days), deleted_at=now.isoformat())


def failure_code(tool, error=None):
    """실패 종류(failure_kind). 사람이 보는 이력의 code는 옛 값 그대로 두고 이 값은 따로 남겨요."""
    if isinstance(error, SQLAlchemyError):
        return 'MEMORY_SAVE_FAILED'
    if isinstance(error, (ValueError, TypeError)) or getattr(error, 'code', None) == 'VALIDATION_FAILED':
        return 'MEMORY_VALIDATION_FAILED'
    if isinstance(error, TimeoutError):
        return 'MEMORY_TIMEOUT'
    return {'extract_parent':'MEMORY_EXTRACTION_FAILED', 'extract_tone':'MEMORY_EXTRACTION_FAILED',
            'suggest_rule':'MEMORY_MODEL_FAILED', 'save_answer':'MEMORY_SAVE_FAILED'}.get(tool, 'MEMORY_SAVE_FAILED')


@best_effort
def dialogue_read(req, rows, body, input_chars, design):
    detail = dict(request_id=str(req['id']), read_messages=len(rows), input_chars=input_chars, **fingerprint(body))
    log.info('request_id=%s design=%s read_messages=%d read_chars=%d %s=%d sha=%s',
             req['id'], design, len(rows), len(body), 'window_chars' if design=='a' else 'input_chars', input_chars,
             detail['sha'], extra={'detail': detail})


def maintenance():
    from app.core.jobs import isolated_step
    from app.modules.memories.memories import expire_care_candidates
    return isolated_step('care_candidates', expire_care_candidates)


def draft_run(feature, target_type):
    """각 초안의 읽기부터 모델 호출까지 같은 맥락으로 감싸요. 중첩 맥락은 기억을 물려받아요."""
    def decorate(fn):
        @wraps(fn)
        def run(first, *args, **kwargs):
            from app.core.db import transaction
            from app.core.config import settings
            if settings.data_backend != "db":
                return fn(first, *args, **kwargs)
            if target_type == 'request' and isinstance(first, Mapping) and 'org_id' in first:
                meta = first
            elif hasattr(first, 'source_id'):
                meta = dict(id=first.source_id, org_id=first.org_id, child_id=first.scope.child_id)
            else:
                key = first.get('request_id') if isinstance(first, Mapping) else first
                table = 'daily_note_inputs' if target_type == 'daily_note_input' else 'requests'
                try:
                    with transaction() as conn:
                        row = conn.execute(text(f'SELECT * FROM {table} WHERE id=:id'), dict(id=key)).mappings().one_or_none()
                        meta = dict(row) if row else None
                except Exception as error:
                    log.warning('기록 실패 step=draft_context error_type=%s', type(error).__name__, exc_info=(type(error), None, None))
                    meta = None
                if meta is None:
                    return fn(first, *args, **kwargs)
            with ai_run(feature, 'writer', org_id=meta['org_id'], child_id=meta.get('child_id'),
                        target_type=target_type, target_id=meta['id']):
                source_token = _sources.set({})
                token = _search.set(None)
                try:
                    result = fn(first, *args, **kwargs)
                    bind_search(result)
                    return result
                finally:
                    _search.reset(token)
                    _sources.reset(source_token)
        return run
    return decorate


@best_effort
def answer_search(req, outcome, similarity=None):
    from app.core.db import transaction
    with transaction() as conn:
        version = conn.scalar(text('SELECT max(id) FROM request_messages WHERE request_id=:id AND org_id=:org'),
                              dict(id=req['id'], org=req['org_id']))
        event = record(conn, req, 'saved_answer_selected', input_version=version, outcome=outcome,
                       similarity_band=None if similarity is None else int(similarity*10), prior_answer_used=False, **RECORD_ONLY)
        _search.set((event['id'], False))


def reuse_approval(conn, req, card, user, choice, content):
    if choice not in ('approve', 'edit_approve') or card['kind'] != 'reply_draft':
        return
    selected = next((d for d in conn.scalars(event_query("""
        SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
        WHERE request_id=:id AND org_id=:org AND action='saved_answer_selected' AND (detail->>'input_version')::bigint=(
            SELECT max(id) FROM request_messages WHERE request_id=:id AND org_id=:org)
        ORDER BY created_at DESC,id DESC
    """), dict(id=req['id'], org=req['org_id'])) if d.get('draft_sha') == fingerprint(card['draft'].get('text',''))['sha']), None)
    if selected:
        record(conn, req, 'saved_answer_approved', card=card, actor_type='user', actor_id=user.id,
               card_version=card['version'], feature='reply', **{k:v for k,v in selected.items() if k not in ('trace_id', *RECORD_ONLY)},
               edit=edit_metrics(card['draft'].get('text',''), content.get('text','')), **RECORD_ONLY)


@best_effort
def supplied(req, memories):
    """legacy의 병렬 읽기 결과는 작성 스레드에서 실제 넘긴 항목만 다시 연결해요."""
    from app.core.db import transaction
    from app.modules.requests.commands import homeroom_teacher
    from app.core.constants import REJECTION_REASON_LABELS
    with transaction() as conn:
        teacher = req.get('teacher_id') or homeroom_teacher(conn, req)
        values = dict(org=req['org_id'], owner=teacher, tones=[r['content'] for r in memories if r['kind']=='tone'],
                      rules=[r['content'] for r in memories if r['kind']=='rule'],
                      codes=list(REJECTION_REASON_LABELS.keys()-{'slot_unavailable','room_unavailable'}))
        ids = [mid for mid, content in conn.execute(pii_text("""SELECT id,content FROM memories
            WHERE org_id=:org AND owner_id=:owner AND kind='tone' AND deleted_at IS NULL
            """, reads=("memories.content",)), {k: values[k] for k in ("org", "owner")})
               if content in values["tones"]]
        rules = [rid for rid, content in conn.execute(pii_text("""SELECT id,rule_text FROM memory_rules
            WHERE org_id=:org AND owner_id=:owner AND status='active' AND reason_code=ANY(:codes)
            """, reads=("memory_rules.rule_text",)), {k: values[k] for k in ("org", "owner", "codes")})
                 if content in values["rules"]]
    note_used(ids, rules)


@best_effort
def dialogue_input(req, body):
    log.info('request_id=%s design=a input_chars=%d', req['id'], len(body))


@best_effort
def observe_input(body):
    current = _search.get()
    if current:
        data = json.loads(body)
        if 'prior_answer' in data:
            _search.set((current[0], data['prior_answer'] is not None))


def observed_model(model, feature="reply", role=None):
    """가림 모델을 감쌀 땐 role을 직접 넘긴다(가림 모델엔 role이 없다)."""
    class Observed:
        def json(self, system, user):
            observe_input(user)
            role_name = role or ("checker" if getattr(model, "role", "") == "CHECKER" else "writer")
            with ai_run(feature, role_name):
                return model.json(system, user)
    return Observed()


@best_effort
def bind_search(result):
    from agents.graphs.answer import card_text
    current = _search.get()
    if current:
        if isinstance(result, dict):
            body = card_text(result.get('draft', result))
        else:
            body = next((c.payload.get('text','') for c in result.cards if c.kind=='reply_draft'), '')
        from app.core.db import transaction
        with transaction() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '250ms'"))
            old = conn.scalar(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail
                FROM events WHERE id=:id FOR UPDATE"""), dict(id=current[0]))
            if old is not None:
                params = event_params(dict(id=current[0], detail=dict(old, draft_sha=fingerprint(body)['sha'], prior_answer_used=current[1])))
                conn.execute(text("UPDATE events SET detail=CAST(:detail AS jsonb),secure_detail=:secure_detail WHERE id=:id"), params)


def deleted_rows(conn, rows, reason):
    for row in rows:
        deleted(conn, row, reason)


def expiring(conn, days):
    rows = conn.execute(text("""SELECT org_id,kind,created_at FROM memories WHERE kind='care_note'
        AND confirm_status='pending' AND deleted_at IS NULL
        AND created_at<=now()-make_interval(days=>:days) ORDER BY id FOR UPDATE"""), dict(days=days)).mappings()
    deleted_rows(conn, rows, 'expired')


def note_child(fn):
    @wraps(fn)
    def run(payload, child, *args, **kwargs):
        sources = _sources.get()
        if sources is None:
            return fn(payload, child, *args, **kwargs)
        with ai_run('daily_note', 'writer', child_id=str(UUID(child['child_id'])),
                    target_type='daily_note_input', target_id=payload['input_id']):
            note_used((*sources.get('None', ()), *sources.get(child['child_id'], ())))
            return fn(payload, child, *args, **kwargs)
    return run


def failure_detail(tool, error=None):
    """tool_failed 이력 칸: code는 옛 값(SAVE_FAILED·VALIDATION_FAILED), 세분한 종류는 failure_kind."""
    invalid = tool == 'propose_rule' and getattr(error, 'code', None) == 'VALIDATION_FAILED'
    return dict(code='VALIDATION_FAILED' if invalid else 'SAVE_FAILED', failure_kind=failure_code(tool, error))
