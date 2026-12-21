"""교직원 질문의 결과만 별도 거래에 남긴다."""

import json
import logging

from app.core.log_policy import fingerprint, write
from app.core.pii_fields import event_params
from app.core.request_id import active_trace_id


def staff_question(user, question, result):
    try:
        detail = dict(tool="staff_ask", **fingerprint(question))
        if result is None:
            detail.update(code="UPSTREAM_UNAVAILABLE", evidence_count=0, trace_id=active_trace_id.get())
        else:
            detail.update(evidence_count=len(result["evidence"]), trace_id=active_trace_id.get())
        write("""
            INSERT INTO events(org_id,actor_type,actor_id,agent_name,action,detail,secure_detail)
            VALUES (:org,'user',:actor,'document',:action,CAST(:detail AS jsonb),:secure_detail) RETURNING id
        """, event_params(dict(org=user.org_id, actor=user.id, action="tool_called" if result is not None else "tool_failed",
                  detail=json.dumps(detail))))
    except Exception as error:
        logging.getLogger(__name__).warning("교직원 질문 기록 실패 error_type=%s", type(error).__name__)
