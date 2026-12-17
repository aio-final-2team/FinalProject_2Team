"""교직원 검토함의 메모리 대역."""
from app.mock import agent_reviews, store


def submit(user, data):
    key = data.source_id(user)
    with store._lock:
        children = store.classroom_children(user, data.classroom_id)
        if data.child_id and not any(c.id == data.child_id for c in children):
            store.deny(user)
        if not any(r["source_id"] == str(key) for r in store.state().agent_reviews.values()):
            teacher = user.id if user.role == "teacher" else store.homeroom_teacher(data.classroom_id)
            agent_reviews.add(user.org_id, data.classroom_id, teacher, "reply_draft", "inquiry", "inquiry",
                              "staff_instruction", key, {"text": "교직원 문의 답변을 확인해 주세요."})
    return key
