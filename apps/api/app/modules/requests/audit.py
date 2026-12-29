"""승인된 분류 칸의 출처와 모델 호출 대상만 기록한다."""

from app.core.ai_runs import ai_run
from app.core.log_policy import RECORD_ONLY, best_effort, fingerprint
from app.modules.requests import supervisor
from app.modules.requests.events import record

CODES = ("topic_key", "urgency", "risk_level", "risk_category", "out_of_scope_kind", "intent")


def request_run(req, role, request_id=None):
    return ai_run("request", role, target_type="request", target_id=request_id or req.get("id"),
                  org_id=req.get("org_id"), child_id=req.get("child_id"))


def incident_run(event, role):
    return ai_run("request", role, target_type=event.source_kind, target_id=event.source_id,
                  org_id=event.org_id, child_id=event.scope.child_id, trace_id=event.trace_id)


def classify(req, body, request_id=None, *, propose=None):
    with request_run(req, "supervisor", request_id):
        proposal = supervisor.classify_scoped(req, body, propose)
    fields = supervisor.validate_proposal(req["type"], body, proposal)
    return attributed(req["type"], fields, proposal)


def attributed(kind, fields, proposal):
    """검증을 통과해 최종 값으로 쓰인 제안만 AI로 센다. 대역이 채우거나 강제한 칸은 구분한다."""
    proposal = proposal if isinstance(proposal, dict) else {}
    ai = {k for k in CODES if k in fields and k in proposal and proposal[k] == fields[k]}
    if kind != "inquiry":
        ai.discard("intent")
    # 종류가 빠진 긴급 제안은 검증에서 내려간다. 이후 안전 규칙이 다시 올려도 코드 판정이다.
    if fields.get("risk_level") == "urgent" and "risk_category" not in ai:
        ai.discard("risk_level")
    if "risk_level" not in ai or fields.get("risk_level") == "normal":
        ai.discard("risk_category")
    if fields.get("risk_level") in ("urgent", "uncertain"):
        ai.discard("out_of_scope_kind")
    sources = {k: "ai" if k in ai else "fallback" for k in CODES if k in fields}
    return dict(fields, classification_sources=sources, proposed_risk_level=proposal.get("risk_level"))


def plan(kind, whole, pieces, proposal, body):
    """감독이 이미 검증한 항목에 출처를 붙인다. 0은 접수 전체, 1부터는 실제 배정 순번이다."""
    masked = supervisor.safe_body(body)
    parts = proposal.get("items") if isinstance(proposal, dict) else None
    parts = [p for p in parts if isinstance(p, dict) and isinstance(p.get("quote"), str)] if isinstance(parts, list) else []
    plan = {0: attributed(kind, whole, proposal)}
    for i, (job, span, fields) in enumerate(pieces, 1):
        # 긴급 보고와 고른 종류의 확인 항목은 모델의 items에 없다. 종류와 인용으로 찾고, 없으면 글 전체 분류를 쓴다.
        part = proposal if len(pieces) == 1 or fields is whole else next(
            (p for p in parts if p.get("work_type") == job and p["quote"] in masked[slice(*span)]), proposal)
        plan[i] = attributed(job, fields, part)
    return plan


def from_plan(fields, plan):
    # 항목 중 하나가 긴급하면 배정 시 사건 전체의 긴급도가 한 번 더 올라갈 수 있다.
    whole = plan.get(0, {})
    sources = {k: source if fields.get(k) == whole[k] else "fallback"
               for k, source in whole.get("classification_sources", {}).items()}
    return dict(fields, classification_sources=sources, proposed_risk_level=whole.get("proposed_risk_level"))


@best_effort
def reason(fields):
    # 감독의 한 줄 가림·길이 검사 뒤에도 이름·건강 정보가 남을 수 있다.
    value = fields.get("risk_reason")
    if fields.get("risk_level") in ("urgent", "uncertain") and isinstance(value, str) and value:
        return fingerprint(value[:supervisor.RISK_REASON_MAX])


@best_effort
def stored_reason(fields):
    # requests.risk_reason은 0040의 보존 계약대로 판단 필요만 저장한다. 긴급 근거는 카드와 이벤트 감사 해시로 간다.
    if fields.get("risk_level") == "uncertain":
        return reason(fields)


def classification(fields):
    sources = fields.get("classification_sources", {})
    detail = dict(classification_sources={k: "ai" if sources.get(k) == "ai" else "fallback"
                                          for k in CODES if k in fields})
    if value := reason(fields):
        detail["risk_reason"] = value
    return detail


def rechecked(conn, req, fields):
    # 추가 글은 첫 접수와 달리 상태 전이나 보호자 SSE의 검색 단계를 다시 만들지 않는다.
    record(conn, req, "tool_called", actor_type="agent", agent_name="supervisor",
           tool="classify_request", **RECORD_ONLY, **classification(fields))
