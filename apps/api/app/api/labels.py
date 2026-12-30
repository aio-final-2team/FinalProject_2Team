"""요청 상태의 화면 표시 이름(T04 2장). 서버가 status_label로 붙여 준다(계약표 2.1·2.2)."""

PARENT_LABELS = {
    "received": "접수됨",
    "classified": "접수됨",
    "needs_info": "정보가 더 필요해요",
    "assigned": "선생님께 전달됨",
    "awaiting_review": "선생님 확인 중",
    "escalated": "원장님 확인 중",
    "on_hold": "확인이 늦어지고 있어요",
    "approved": "선생님 확인 완료",
    "sent_or_booked": "답변 도착",
    "completed": "완료",
    "rejected": "처리할 수 없는 요청이에요",
}

STAFF_LABELS = {
    "received": "접수",
    "classified": "미배정",
    "needs_info": "학부모 응답 대기",
    "assigned": "준비 중",
    "awaiting_review": "확인 필요",
    "escalated": "원장 보고",
    "on_hold": "보류",
    "approved": "승인됨",
    "sent_or_booked": "발송됨",
    "completed": "완료",
    "rejected": "반려",
}


CONSULT_REPLIED = "선생님 글을 확인해 주세요"  # 상담에서 담임이 글로 답한 때


def parent_label(status: str, request_type: str, assignee_id, parent_confirmed_at=None, *, cancelled_by_parent=False,
                 consult_cancelled=False, consult_question=False, intent=None, assignee_role=None) -> str:
    """상담은 같은 상태라도 표시가 다르다(needs_info = 시간 고르기, 고를 시간 없이 되물었으면 정보 요청, sent_or_booked = 예약 확정)."""
    if consult_cancelled and request_type == "consultation" and status == "rejected":
        return "상담 취소됨"
    if request_type in ("medication", "pickup"):
        if status == "rejected" and cancelled_by_parent:
            return "취소함"
        if status == "rejected" and request_type == "medication":
            return "투약하지 않음"
        return {"received": "선생님 확인 대기", "assigned": "선생님 확인 완료",
                "completed": "투약 완료" if request_type == "medication" else "인계 완료"}.get(status, PARENT_LABELS[status])
    if status in ("assigned", "awaiting_review", "on_hold") and not assignee_id:
        return "담당 선생님 배정 중"
    if request_type == "consultation":
        if status == "needs_info" and consult_question == "sent":
            return CONSULT_REPLIED
        if status == "needs_info" and not consult_question:
            return "시간을 골라 주세요"
        if status == "sent_or_booked":
            return "예약 확정"
    if request_type == "inquiry" and status == "completed" and intent == "notice":
        return "선생님이 확인했어요"  # 답을 바라지 않고 알려 준 글이다. 답장을 받은 것처럼 읽히지 않게 한다
    if request_type == "complaint" and status == "sent_or_booked" and parent_confirmed_at:
        return "확인함 · 선생님이 마무리하고 있어요"
    if assignee_role == "director":
        return {"assigned": "원장님께 전달됨", "awaiting_review": "원장님 확인 중", "approved": "원장님 확인 완료"}.get(status, PARENT_LABELS[status])
    return PARENT_LABELS[status]


def staff_label(status: str, request_type: str, assignee_id=None, parent_confirmed_at=None, *, card_kind=None,
                cancelled_by_parent=False, consult_cancelled=False) -> str:
    if consult_cancelled and request_type == "consultation" and status == "rejected":
        return "상담 취소됨"
    if status == "escalated" and card_kind == "reply_draft":
        return "원장 확인 중"
    if request_type in ("medication", "pickup"):
        return parent_label(status, request_type, assignee_id, cancelled_by_parent=cancelled_by_parent)
    if request_type == "consultation" and status == "sent_or_booked":
        return "예약됨"
    return STAFF_LABELS[status]


def note_batch_label(status, draft_status, validation_result=None):
    if draft_status == "failed":
        return "만들기 실패 · 다시 만들기"
    if draft_status in ("queued", "running"):
        return "만드는 중"
    if status != "done" and validation_result == "all_children_template":
        return "AI가 못 만들었어요 · 직접 쓰거나 다시 만들기"
    return "완료" if status == "done" else "확인 필요"


def notice_kinds(agent_ids, events):
    """실제로 보낸 안내만 메시지에 연결해요. 옛 이력에 번호가 없으면 일대일일 때만 연결해요."""
    from app.core.constants import OUT_OF_SCOPE_MESSAGES

    notices = [(detail.get("message_id"), detail.get("kind") if action == "out_of_scope_answered"
                else detail.get("scope_notice_kind")) for action, detail in events
               if action == "out_of_scope_answered" or (action == "checked" and "scope_notice_kind" in detail)]
    result = {}
    for mid, kind in notices:
        if mid is None and len(agent_ids) == len(notices) == 1:
            mid = agent_ids[0]
        if mid in agent_ids and isinstance(kind, str) and (kind == "fee" or kind in OUT_OF_SCOPE_MESSAGES):
            result[mid] = kind
    return result


def resolution(status, cancelled_by_parent, consult_cancelled):
    if status == "rejected":
        return "cancelled" if cancelled_by_parent or consult_cancelled else "rejected"
    return None


def timeline_stage(status):
    if status in ("received", "classified"):
        return "received"
    if status in ("assigned", "needs_info", "awaiting_review", "approved", "on_hold", "escalated"):
        return "review"
    if status == "sent_or_booked":
        return "answered"
    if status in ("completed", "rejected"):
        return "closed"
    return None
