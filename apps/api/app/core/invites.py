"""초대 유효성·보호자 확인·가입 실패 제한을 두 저장소가 함께 지켜요."""

from datetime import timedelta
from uuid import uuid4

from app.core import signup
from app.core.constants import SIGNUP_JOIN_MAX_FAILURES, SIGNUP_JOIN_WINDOW_SECONDS
from app.core.errors import ApiError


def new_invite(user, body):
    code, at = signup.new_invite_code(), signup.now()
    return {"id": uuid4(), "org_id": user.org_id, **body.model_dump(),
            "code_hash": signup.hash_code(code, purpose="invite"), "expires_at": at + timedelta(days=7),
            "created_by": user.id, "used_by_account": None, "used_at": None, "revoked_at": None,
            "created_at": at}, code


def live(row):
    return row is not None and row["expires_at"] > signup.now() and not row["used_at"] and not row["revoked_at"]


def check_inviter(user, kind):
    if kind == "teacher" and user.role != "director":
        raise ApiError(403, "FORBIDDEN_ROLE", "선생님 초대는 원장님이 할 수 있어요.")


def recent_failures(values):
    return [at for at in values if at > signup.now() - timedelta(seconds=SIGNUP_JOIN_WINDOW_SECONDS)]


def rate_error(values):
    if len(values) >= SIGNUP_JOIN_MAX_FAILURES:
        return ApiError(429, "RATE_LIMITED", "가입 확인을 여러 번 틀렸어요. 한 시간 뒤에 다시 해 주세요.")
    return None


def join_error(invite, account, birth_date, child_birth_date, requested):
    if not live(invite):
        return ApiError(422, "INVITE_INVALID", "초대 코드를 다시 확인해 주세요. 시간이 지났거나 취소된 코드일 수 있어요.")
    if invite["phone"] != account.phone:
        return ApiError(403, "INVITE_PHONE_MISMATCH", "초대받은 번호로 가입해 주세요.")
    if requested:
        return ApiError(409, "JOIN_ALREADY_REQUESTED", "이미 접수한 초대예요. 원에 확인해 주세요.")
    if invite["kind"] == "guardian" and (child_birth_date is None or birth_date != child_birth_date):
        return ApiError(422, "BIRTH_DATE_MISMATCH", "아이 생년월일을 다시 확인해 주세요.")
    return None


def check_decision(row, invite, approve):
    if row["status"] != "pending":
        raise ApiError(409, "JOIN_ALREADY_DECIDED", "이미 결정한 요청이에요.")
    if approve and not live(invite):
        raise ApiError(409, "INVITE_INVALID", "유효한 초대가 아니에요. 초대를 다시 받아 주세요.")
