"""인계자 확인 안내의 저장·표시 계약. 글 뜻은 읽지 않고 입력 판과 등록값만 비교해요."""
from app.core.care import RELATIONS

CHECK = "pickup_person"
READ = "pickup_text_check"
SENT_RELATION = "pickup_relation_submitted"
IDENTITY = ("pickup_guardian_id", "pickup_name", "pickup_relation")


def registered_detail(detail, guardian, *, relation_sent=True):
    """등록값으로 정규화하기 전에 보낸 관계를 보존해요. 새 사람 선택은 옛 관계 경고를 이어 받지 않아요."""
    result = dict(detail)
    if relation_sent:
        said = (detail.get("pickup_relation") or "").strip()
        result.pop(SENT_RELATION, None)
        if said and said not in (guardian["pickup_relation"], RELATIONS.get(guardian["pickup_relation"])):
            result[SENT_RELATION] = said
    result.update(guardian)
    return result


def token(current):
    day = current.get("care_date")
    return [current["version"], str(day) if day else None, *(current.get(k) for k in IDENTITY)]


def decorate(req_type, detail, current):
    """현재 판의 답만 보여요. 못 읽은 것은 같다는 뜻이 아니에요. 안내는 확인·완료를 막지 않아요."""
    notice = None
    if req_type == "pickup" and any(current.get(k) for k in IDENTITY):
        result = detail.get(READ) or {}
        checked = result.get("token") == token(current)
        submitted = detail.get(SENT_RELATION)
        if submitted or checked and result.get("differs"):
            notice = {"state": "different", "person": result.get("person") if checked and result.get("differs") else None,
                      "submitted_relation": submitted}
        elif not checked:
            notice = {"state": "pending", "person": None, "submitted_relation": None}
    current["pickup_notice"] = notice
    current["care_checks"] = [c for c in current["care_checks"] if c != CHECK] + ([CHECK] if notice else [])
    return current
