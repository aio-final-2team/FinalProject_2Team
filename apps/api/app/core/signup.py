"""두 저장소가 함께 쓰는 계정·번호·인증 코드 규칙이에요."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
from uuid import UUID, uuid4

from app.core.config import settings
from app.core.constants import SIGNUP_PHONE_MAX_ATTEMPTS
from app.core.errors import ApiError

INVITE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


@dataclass
class Account:
    id: UUID
    phone: str | None
    display_name: str
    password_hash: str | None = None
    kakao_id: str | None = None
    token_version: int = 0
    is_active: bool = True
    phone_verified_at: datetime | None = None
    created_at: datetime | None = None
    deleted_at: datetime | None = None
    join_failures: list[datetime] = field(default_factory=list)


@dataclass
class PhoneVerification:
    id: UUID
    phone: str
    code_hash: str
    expires_at: datetime
    created_at: datetime
    purpose: str = "signup"
    attempts: int = 0
    verified_at: datetime | None = None


def now() -> datetime:
    return datetime.now(timezone.utc)


def active_account(account):
    if account is None or not account.is_active or account.phone is None:
        raise ApiError(401, "UNAUTHENTICATED")
    return account


def check_unlink(account):
    active_account(account)
    if not account.password_hash:
        raise ApiError(409, "PASSWORD_REQUIRED", "비밀번호가 없어 카카오 연결을 해제할 수 없어요.")


def check_withdrawal(account, password, last_director):
    from app.core.users import password_matches
    active_account(account)
    if account.password_hash and password is None:
        # 로그인한 기기만 있으면 탈퇴되지 않게, 비밀번호가 있는 계정은 한 번 더 확인해요.
        raise ApiError(422, "PASSWORD_REQUIRED", "탈퇴하려면 비밀번호를 넣어 주세요.")
    if password is not None and not password_matches(account.password_hash, password):
        raise ApiError(401, "UNAUTHENTICATED", "비밀번호가 맞지 않아요.")
    if last_director:
        raise ApiError(409, "LAST_DIRECTOR", "원에 다른 원장이 있어야 탈퇴할 수 있어요.")


def phone_challenge(phone: str, recent_count: int) -> tuple[PhoneVerification, str]:
    if recent_count >= 5:
        raise ApiError(429, "RATE_LIMITED", "인증번호는 한 시간에 다섯 번까지 받을 수 있어요.")
    code, at = new_phone_code(), now()
    return PhoneVerification(uuid4(), phone, hash_code(code, purpose=f"signup:{phone}"),
                             at + timedelta(minutes=5), at), code


def check_phone_code(row: PhoneVerification | None, code: str) -> ApiError | None:
    # 틀린 횟수도 저장해야 하므로 저장소가 커밋한 뒤 오류를 내요.
    if row is None:
        return ApiError(422, "CODE_INVALID", "인증번호를 먼저 받아 주세요.")
    if row.attempts >= SIGNUP_PHONE_MAX_ATTEMPTS:
        return ApiError(429, "LOCKED", "확인 횟수를 넘었어요. 인증번호를 다시 받아 주세요.")
    if row.expires_at <= now():
        return ApiError(422, "CODE_EXPIRED", "인증번호 시간이 지났어요. 다시 받아 주세요.")
    if not verify_code(code, row.code_hash, purpose=f"signup:{row.phone}"):
        row.attempts += 1
        locked = row.attempts == SIGNUP_PHONE_MAX_ATTEMPTS
        return ApiError(429 if locked else 422, "LOCKED" if locked else "CODE_INVALID",
                        "인증번호가 맞지 않아요. 다섯 번 틀리면 다시 받아야 해요.")
    row.verified_at = now()
    return None


def normalize_phone(phone: str) -> str:
    value = re.sub(r"[\s()-]", "", phone)
    if not re.fullmatch(r"010[0-9]{8}", value):
        raise ApiError(422, "VALIDATION_FAILED", "010으로 시작하는 휴대폰 번호 11자리를 넣어 주세요.")
    return value


def new_phone_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def new_invite_code() -> str:
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(8))


def hash_code(code: str, *, purpose: str) -> str:
    # 짧은 번호를 DB 유출만으로 대입하지 못하도록 서버 키로 해시해요.
    return hmac.new(settings.jwt_secret.encode(), f"{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


def verify_code(code: str, code_hash: str, *, purpose: str) -> bool:
    return hmac.compare_digest(hash_code(code, purpose=purpose), code_hash)
