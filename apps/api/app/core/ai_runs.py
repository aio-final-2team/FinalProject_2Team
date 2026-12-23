"""모델 호출마다 요약 한 행. 검사 결과가 호출 뒤에 나오면 그 행에 종류만 덧붙인다."""

import json
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from uuid import UUID

from app.core.log_policy import best_effort, fingerprint, identifier, is_debug, write
from app.core.request_id import active_trace_id


@dataclass(frozen=True)
class _Run:
    meta: dict
    memories: tuple = ()
    rules: tuple = ()
    last_id: UUID | None = None
    attempts: tuple | None = ()  # 저장에 실패한 호출은 None으로 닫아 뒤늦은 판정이 다음 행에 섞이지 않게 한다.


_current = ContextVar("ai_run", default=None)


@contextmanager
def ai_run(feature, role, *, prompt_version=None, target_type=None, target_id=None,
           child_id=None, org_id=None, trace_id=None):
    parent = _current.get()
    # 같은 작업 안의 검사 호출은 대상과 기억을 물려받되 다른 원·아이의 맥락은 섞지 않는다.
    if parent and org_id is not None and org_id != parent.meta["org"]:
        parent = None
    if parent:
        org_id = parent.meta["org"]
        trace_id = trace_id or parent.meta["trace"]
        if child_id is not None and child_id != parent.meta["child"]:
            parent = None
    outer = parent.meta if parent else {}
    if target_type is None and target_id is None:
        target_type, target_id = outer.get("target_type"), outer.get("target_id")
    meta = dict(feature=feature, role=role, version=prompt_version, org=org_id,
                child=child_id or outer.get("child"), trace=trace_id or active_trace_id.get(),
                target_type=target_type, target_id=target_id)
    token = _current.set(_Run(meta, parent.memories, parent.rules) if parent else _Run(meta))
    try:
        yield
    finally:
        saved = _current.get().last_id
        _current.reset(token)
        outer_run = _current.get()
        if saved and outer_run:
            # 안쪽 호출이 남긴 행을 바깥 맥락이 이어받아, 바깥에서 알린 검사 결과가 그 행에 붙게 한다.
            _current.set(replace(outer_run, last_id=saved))


@best_effort
def note_used(memory_ids=(), rule_ids=()):
    run = _current.get()
    if run:
        memories = tuple(dict.fromkeys(run.memories + tuple(map(int, memory_ids))))
        rules = tuple(dict.fromkeys(run.rules + tuple(str(UUID(str(v))) for v in rule_ids)))
        _current.set(replace(run, memories=memories, rules=rules))


def _issues(attempts):
    counts = Counter(code for attempt in attempts for code in attempt)
    return dict(codes=json.dumps(counts), detail=json.dumps({"attempts": attempts}) if attempts and is_debug() else None)


@best_effort
def note_issues(codes):
    run = _current.get()
    if run and run.attempts is not None:
        # 호출부가 검증한 종류 코드만 받는다. 설명·문장·검사 응답 객체는 복사하지 않는다.
        if isinstance(codes, str):
            codes = [codes]
        attempt = tuple(c for c in codes if isinstance(c, str) and c.isidentifier())
        attempts = (*run.attempts, attempt)
        _current.set(replace(run, attempts=attempts))
        if run.last_id:
            write("""UPDATE ai_runs SET check_issue_codes=CAST(:codes AS jsonb),detail=coalesce(CAST(:detail AS jsonb),detail)
                     WHERE id=:id RETURNING id""", dict(id=run.last_id, **_issues(attempts)))


@best_effort
def record(*, model, price_version=None, retry_stats=None, role=None, prompt_version=None, prompt_tokens=0, completion_tokens=0,
           latency_ms=0, retries=0, outcome="ok", error_type=None, input_chars=0, output_text=None, refusal=None):
    """refusal은 모델 회사가 거절한 상태·코드와 가린 문구다(agents.llm.refusal). 보낸 글·받은 글은 싣지 않는다."""
    run = _current.get()
    meta = run.meta if run else dict(feature="unknown", role=role or "unknown", version=None,
                                     org=None, child=None, trace=active_trace_id.get(), target_type=None, target_id=None)
    attempts = run.attempts if run and run.attempts and not run.last_id else ()
    if run:
        _current.set(replace(run, last_id=None, attempts=None))
    output = fingerprint(output_text)
    stats = {identifier(code): dict(count=int(v["count"]), wait_ms=int(v["wait_ms"]))
             for code, v in (retry_stats or {}).items()}
    row_id = write("""
        INSERT INTO ai_runs(org_id,child_id,feature,role,model,prompt_version,prompt_tokens,completion_tokens,
            latency_ms,retries,outcome,error_type,check_issue_codes,memory_ids,rule_ids,input_chars,output_chars,
            output_sha,target_type,target_id,trace_id,detail,price_version,retry_stats)
        VALUES (:org,:child,:feature,:role,:model,:version,:prompt,:completion,:ms,:retries,:outcome,:error,
            CAST(:codes AS jsonb),CAST(:memories AS jsonb),CAST(:rules AS jsonb),:inputs,:outputs,:sha,
            :target_type,:target_id,:trace,coalesce(CAST(:refusal AS jsonb),CAST(:detail AS jsonb)),:price,
            CAST(:stats AS jsonb)) RETURNING id
    """, dict({k: identifier(v) for k, v in meta.items()}, model=identifier(model),
              price=identifier(price_version or "unconfigured"), stats=json.dumps(stats),
              version=identifier(meta["version"] or prompt_version), prompt=prompt_tokens, completion=completion_tokens,
              ms=latency_ms, retries=retries, outcome=outcome, error=identifier(error_type), **_issues(attempts),
              refusal=json.dumps({"refusal": refusal}) if refusal else None,
              memories=json.dumps(run.memories if run else []), rules=json.dumps(run.rules if run else []),
              inputs=input_chars, outputs=output["chars"], sha=output["sha"] if output_text is not None else None))
    if run:
        _current.set(replace(run, last_id=row_id, attempts=attempts))
    return row_id
