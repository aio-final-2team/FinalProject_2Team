"""[제안] 역할별 확인·동의 항목과 현재 약관 판을 함께 검사해요. 필수·선택을 나눈 근거는 Docs/Step5/개인정보_법령_대조.md 2장이에요."""

from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError

# 앞의 셋은 서비스 계약에 꼭 필요한 내용을 알리고 확인받는 항목이고, 뒤의 넷이 동의예요.
# 건강·얼굴 정보는 민감정보라 다른 항목과 따로 받아요(개인정보 보호법 제23조①1호).
LABELS = {
    "terms": "이용약관 확인(유치온은 생성형 AI로 답과 알림장 초안을 만들어요)",
    "privacy": "개인정보 처리 안내 확인(이름·휴대폰 번호·역할·쓴 글은 서비스에 꼭 필요해 동의 없이 처리해요)",
    "ai_processing": "쓴 글이 답과 초안을 만들기 위해 국외 AI 사업자(OpenAI, 미국)에게 전송됨을 확인",
    "child_info": "자녀 개인정보(이름·생년월일·반·사진·알림장) 처리에 보호자로서 동의",
    "child_health": "자녀 건강·투약 정보(민감정보) 처리에 동의",
    "child_face": "자녀 얼굴 특징정보(민감정보) 처리에 동의(반 사진에서 AI가 우리 아이를 찾아 아이별로 나눠 전하는 데 꼭 필요해요)",
    "neighborhood_share": "[선택] 다른 보호자가 동네 공개한 글에 우리 아이가 표시된 사진이 같은 동네 다른 원 학부모에게 보이는 데 동의",
}
# 없어도 서비스가 되는 정보라 동의하지 않아도 가입돼요(개인정보 보호법 제16조③·제22조⑤). 언제든 끌 수 있어요.
OPTIONAL = ("neighborhood_share",)


def items_for(role):
    """그 역할에 보여 주는 항목 전부(필수 + 선택)."""
    return list(LABELS) if role == "parent" else list(LABELS)[:3]


def required_items(role):
    return [item for item in items_for(role) if item not in OPTIONAL]


def validate(user, items, terms_version, agreed=()):
    """저장할 항목을 돌려줘요. 필수 항목은 이번에 보냈거나 이미 받은 것이어야 해요."""
    allowed = items_for(user.role)
    if terms_version != CONSENT_VERSION:
        raise ApiError(409, "CONSENT_VERSION_MISMATCH", terms_version=CONSENT_VERSION)
    if set(items) - set(allowed):
        raise ApiError(422, "VALIDATION_FAILED", items=sorted(set(items) - set(allowed)))
    missing = [item for item in required_items(user.role) if item not in items and item not in agreed]
    if missing:
        raise ApiError(422, "CONSENT_INCOMPLETE", missing_items=missing)
    return [item for item in allowed if item in items]


def check_withdraw(user, item):
    if item not in items_for(user.role):
        raise ApiError(404, "NOT_FOUND")
    if item not in OPTIONAL:
        raise ApiError(422, "VALIDATION_FAILED", field="item", problem="필수 항목은 탈퇴로 거둘 수 있어요.")


def view(role, agreed):
    items = [{"item": item, "label": LABELS[item], "required": item not in OPTIONAL, "agreed_at": agreed.get(item)}
             for item in items_for(role)]
    return {"terms_version": CONSENT_VERSION,
            "complete": all(i["agreed_at"] is not None for i in items if i["required"]), "items": items}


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
