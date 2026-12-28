"""접근 기록에는 사용자와 자원의 식별자만 남긴다."""

import logging
from contextvars import ContextVar
from functools import wraps
from uuid import UUID

from sqlalchemy import text

from app.core.log_policy import best_effort, identifier, write
from app.core.request_id import active_trace_id
from app.core.request_rules import RECLASSIFY_TYPES

# 동기 의존성과 라우트는 별도 스레드에서 돌아도 같은 요청의 기록 칸을 공유한다.
pending = ContextVar("access", default=None)
# 지울 후보 API 8개(12/28). 원래 기록은 묶음 이름(feed_photo 등)으로 남거나 교사 쓰기는 안 남아 주소별로 못 세서,
# 불릴 때마다 'call' 한 줄을 따로 남긴다. 전체 QA 동안 한 번도 안 불리면 주소를 지우고, 이 줄도 같이 지운다.
WATCHED = {"resources.close_notes", "staff_instructions.submit", "staff_instructions.preparation",
           "staff_instructions.summary", "insights.edits", "feed.face_review", "feed.face_confirm", "feed.detail"}


def mark(**fields):
    if (data := pending.get()) is not None:
        data.update(fields)


@best_effort
def record_access(*, user, action, resource_type, resource_id=None, result="ok", org_id=None):
    ids = resource_id if isinstance(resource_id, list) else [resource_id]
    return write("""
        INSERT INTO access_logs(org_id,user_id,role,action,resource_type,resource_id,result,trace_id)
        SELECT :org,:user,:role,:action,:resource,id,:result,:trace FROM unnest(CAST(:ids AS text[])) AS t(id)
        RETURNING id
    """, dict(org=org_id or getattr(user, "org_id", None), user=getattr(user, "id", None),
              role=identifier(getattr(user, "role", None)), action=identifier(action),
              resource=identifier(resource_type), ids=list(map(identifier, ids)), result=identifier(result),
              trace=identifier(active_trace_id.get())))


@best_effort
def _page(kind, page):
    groups = {}
    for row in page["items"]:
        target = row.get("target") or {}
        if target.get("work_type") == "consult_prep":
            groups.setdefault("consult_prep", []).append(str(UUID(target["source_id"])))
        else:
            groups.setdefault(kind, []).append(row["id"])
    mark(groups=groups or {kind.removesuffix("_list") + "_list": None})


def viewed(kind, page):
    _page(kind, page)
    return page


@best_effort
def finish(request, status):
    endpoint = request.scope.get("endpoint")
    if not endpoint:
        return
    data = pending.get()
    user = data.get("user")
    name = endpoint.__name__
    auth = request.scope["route"].path.removeprefix("/api/v1").startswith(("/auth/", "/signup/"))
    result = "ok" if status < 400 else {401: "failed", 403: "denied", 404: "missing", 422: "invalid"}.get(status, "failed")
    if auth:
        action = "login" if name == "kakao_login" else name
        code = getattr(request.state, "error_code", None)
        if code and code not in ("UNAUTHENTICATED", "VALIDATION_FAILED"):
            result = code
        record_access(user=user, action=action, resource_type=name, resource_id=data.get("account"),
                      result=data.get("result", result) if status < 500 else result)
    elif status == 401 and data.get("result") == "expired":
        record_access(user=None, action="authenticate", resource_type=name, result="expired")
    elif user and (request.method == "GET" or user.role == "director") and name != "screen_entry":
        action = "admin" if request.method != "GET" or name == "overview" else "view"
        resource = name if name == "overview" else data.get("resource", endpoint.__module__.split(".")[-1] + "." + name)
        # 경로 매개변수는 검증 실패한 글이나 추적 문자열일 수도 있어 UUID만 받는다.
        key = next((v for k, v in request.path_params.items() if k.endswith("_id") and k != "child_id"), None)
        try:
            key = UUID(str(key)) if key else None
        except ValueError:
            key = None
        groups = data.get("groups") if status < 400 else None
        for kind, ids in (groups or {resource: key}).items():
            record_access(user=user, action=action, resource_type=kind, resource_id=ids,
                          result=data.get("result", result) if status == 404 else result)
    if user and (watched := endpoint.__module__.split(".")[-1] + "." + name) in WATCHED:
        record_access(user=user, action="call", resource_type=watched, result=result)


def audit_memo(read):
    @wraps(read)
    def guarded(conn, org_id, user, booking_id):
        try:
            memo = read(conn, org_id, user, booking_id)
        except Exception as error:
            record_access(user=user, action="view", resource_type="consult_prep", resource_id=booking_id,
                          result="denied" if isinstance(error, PermissionError) else "failed")
            raise
        record_access(user=user, action="view", resource_type="consult_prep", resource_id=booking_id)
        logging.getLogger(__name__).info("consult_prep summaries=%d observations=%d",
                                         len(memo["summaries"]), len(memo["observations"]))
        return memo
    return guarded


def reaction_counts(org_id, feature, since):
    """원별 보호자 열람, 알림장 답장 또는 회신 뒤 추가 글, 이전 사건을 이은 재문의."""
    from app.core.db import transaction

    with transaction() as c:
        return dict(c.execute(text("""
            WITH threads AS (
                SELECT id,requester_id FROM requests WHERE org_id=:org AND
                  ((:feature='daily_note' AND source_note_id IS NOT NULL)
                   OR (:feature='reply' AND type=ANY(:types)))
            )
            SELECT (SELECT count(*) FROM access_logs WHERE org_id=:org AND role='parent' AND action='view'
                    AND resource_type=:feature AND result='ok' AND created_at>=:since) AS views,
              CASE WHEN :feature='daily_note' THEN
                (SELECT count(*) FROM requests WHERE org_id=:org AND source_note_id IS NOT NULL AND created_at>=:since)
              WHEN :feature='reply' THEN
                (SELECT count(*) FROM request_messages m JOIN threads t ON t.id=m.request_id
                 WHERE m.org_id=:org AND m.sender_id=t.requester_id AND m.created_at>=:since
                   AND EXISTS (SELECT FROM request_messages s WHERE s.org_id=:org AND s.request_id=t.id
                       AND s.id<m.id AND (s.sender_type='agent' OR s.sender_id<>t.requester_id)))
              ELSE 0 END AS followups,
              (SELECT count(*) FROM requests r JOIN threads t ON t.id=r.previous_request_id
               WHERE r.org_id=:org AND r.requester_id=t.requester_id AND r.created_at>=:since) AS reinquiries
        """), dict(org=org_id, feature=feature, since=since, types=list(RECLASSIFY_TYPES))).mappings().one())
