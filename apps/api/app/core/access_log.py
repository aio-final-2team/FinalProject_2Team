"""접근 기록에는 사용자와 자원의 식별자만 남긴다."""

from app.core.log_policy import best_effort, identifier, write
from app.core.request_id import active_trace_id


@best_effort
def record_access(*, user, action, resource_type, resource_id=None, result="ok", org_id=None):
    return write("""
        INSERT INTO access_logs(org_id,user_id,role,action,resource_type,resource_id,result,trace_id)
        VALUES (:org,:user,:role,:action,:resource,:id,:result,:trace) RETURNING id
    """, dict(org=org_id or getattr(user, "org_id", None), user=getattr(user, "id", None),
              role=identifier(getattr(user, "role", None)), action=identifier(action),
              resource=identifier(resource_type), id=identifier(resource_id), result=identifier(result),
              trace=identifier(active_trace_id.get())))
