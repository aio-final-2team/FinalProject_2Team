"""두 저장소가 함께 쓰는 계정·번호·인증 코드 규칙이에요."""

from dataclasses import dataclass
from datetime import datetime
import hashlib
import hmac
import re
import secrets
from uuid import UUID

from app.core.config import settings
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
