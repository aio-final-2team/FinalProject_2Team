"""[제안] 역할별 확인·동의 항목과 현재 약관 판을 함께 검사해요. 항목마다 근거는 Docs/Step5/개인정보_법령_대조.md 2장이에요."""

from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError

# 앞의 셋은 서비스 계약에 꼭 필요한 내용을 알리고 확인받는 항목이고, 뒤의 넷이 동의예요. 전부 가입에 필요해요.
# 건강·얼굴 정보는 민감정보라 다른 항목과 따로 받아요(개인정보 보호법 제23조①1호).
LABELS = {
    "terms": "이용약관 확인(유치온은 생성형 AI로 답과 알림장 초안을 만들어요)",
    "privacy": "개인정보 처리 안내 확인(이름·휴대폰 번호·역할·쓴 글은 서비스에 꼭 필요해 동의 없이 처리해요)",
    "ai_processing": "쓴 글·반 사진·상담 녹음이 답과 초안을 만들고 사진 흐림을 확인하기 위해 국외 AI 사업자(OpenAI·TypeSafe, 미국)에게 전송됨을 확인",
    "child_info": "자녀 개인정보(이름·생년월일·반·사진·알림장) 처리에 보호자로서 동의",
    "child_health": "자녀 건강·투약 정보(민감정보) 처리에 동의",
    "child_face": "자녀 얼굴 특징정보(민감정보) 처리에 동의(반 사진에서 AI가 우리 아이를 찾아 아이별로 나눠 전하는 데 꼭 필요해요)",
    "neighborhood_share": "다른 보호자가 동네 공개한 글에 우리 아이가 표시된 사진이 같은 동네 다른 원 학부모에게 보이는 데 동의(같은 동네 원끼리 사진 소식을 나누는 동네 칸에 꼭 필요해요)",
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


def complete(user, connection=None):
    from app import backend
    return (backend.consents.get(user, connection) if connection is not None else backend.consents.get(user))["complete"]


def require_complete(user, connection=None):
    if not complete(user, connection):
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
