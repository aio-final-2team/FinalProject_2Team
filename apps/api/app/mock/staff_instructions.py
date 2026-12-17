"""교직원 검토함의 메모리 대역."""
from agents.compare import holds
from app.mock import agent_reviews, store
from app.modules.requests.supervisor import validate_proposal


def submit(user, data):
    key = data.source_id(user)
    with store._lock:
        children = store.classroom_children(user, data.classroom_id)
        if data.child_id and not any(c.id == data.child_id for c in children):
            store.deny(user)
        if any(r["source_id"] == str(key) for r in store.state().agent_reviews.values()):
            return key
        stop = holds.classification(validate_proposal("inquiry", data.body, {}))
        if stop and stop.skip_worker:
            agent_reviews.add(user.org_id, data.classroom_id, store.director_of(user.org_id), "director_report",
                              "human", "inquiry", "staff_instruction", key, {"summary": stop.reason},
                              {stop.code: {"reason": stop.reason}} if stop.hold else None)
        else:
            teacher = user.id if user.role == "teacher" else store.homeroom_teacher(data.classroom_id)
            agent_reviews.add(user.org_id, data.classroom_id, teacher, "reply_draft", "inquiry", "inquiry",
                              "staff_instruction", key, {"text": "교직원 문의 답변을 확인해 주세요."})
    return key
