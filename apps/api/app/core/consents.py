"""[제안] 역할별 필수 동의와 현재 약관 판을 함께 검사해요."""

from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError

LABELS = {
    "terms": "이용약관", "privacy": "개인정보 수집·이용",
    "ai_processing": "쓴 글이 AI 처리를 위해 국외 AI 사업자(OpenAI, 미국)에게 전송되고, 처리 기록은 점검을 위해 LangSmith(미국)에 14일 보관됨",
    "child_info": "자녀 개인정보", "child_health": "자녀 건강·투약 정보", "child_face": "자녀 얼굴로 찾기",
    "neighborhood_share": "내가 동네 공개를 켠 글과 우리 아이가 나온 다른 보호자의 동네 공개 글은 같은 동네 다른 원 학부모에게 사진까지 그대로 보임",
}


def required_items(role):
    return list(LABELS) if role == "parent" else list(LABELS)[:3]


def validate(user, items, terms_version):
    required = required_items(user.role)
    if terms_version != CONSENT_VERSION:
        raise ApiError(409, "CONSENT_VERSION_MISMATCH", terms_version=CONSENT_VERSION)
    if set(items) - set(required):
        raise ApiError(422, "VALIDATION_FAILED", items=sorted(set(items) - set(required)))
    missing = [item for item in required if item not in items]
    if missing:
        raise ApiError(422, "CONSENT_INCOMPLETE", missing_items=missing)
    return required


def view(role, agreed):
    items = [{"item": item, "label": LABELS[item], "required": True, "agreed_at": agreed.get(item)}
             for item in required_items(role)]
    return {"terms_version": CONSENT_VERSION, "complete": all(i["agreed_at"] is not None for i in items),
            "items": items}


def memory_kinds(agreed):
    """보호자 기억 후보로 저장할 수 있는 종류. 국외 AI 전송 동의가 없으면 없고, 돌봄 메모는 자녀 정보·건강 동의까지 있어야 해요."""
    if "ai_processing" not in agreed:
        return set()
    return {"preference", "care_note"} if {"child_info", "child_health"} <= set(agreed) else {"preference"}


def complete(user):
    from app import backend
    return backend.consents.get(user)["complete"]


def require_complete(user):
    if not complete(user):
        raise ApiError(403, "CONSENT_REQUIRED")


def check_classroom(user, classroom_id, org_id):
    from app import backend
    if org_id != user.org_id:
        raise ApiError(404, "NOT_FOUND")
    if user.role == "parent" or (user.role == "teacher"
                                and classroom_id not in backend.users.classroom_ids_of(user.id)):
        raise ApiError(403, "FORBIDDEN_ROLE")


def child_view(child_id, display_name, guardians, completed):
    count = len(set(guardians) & completed)
    return {"child_id": child_id, "display_name": display_name, "guardians_total": len(guardians),
            "guardians_complete": count, "complete": count > 0}
