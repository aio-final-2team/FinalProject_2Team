"""JWT 발급·검증과 역할 검사(API 설계 문서 1.2, 4.2).

토큰에는 sub·org·role·ver·iat·exp를 넣는다. 반 소속·아이 관계는 요청마다 저장소에서 본다.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.access_log import mark
from app.core.config import settings
from app.core.errors import ApiError
from app import backend

Role = Literal["parent", "teacher", "director"]
_bearer = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    id: UUID
    org_id: UUID
    role: Role


def issue_token(user) -> str:
    mark(user=user)
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user.id),
        "org": str(user.org_id),
        "role": user.role,
        "ver": user.token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.jwt_access_ttl_hours)).timestamp()),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def current_user(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if cred is None:
        raise ApiError(401, "UNAUTHENTICATED")
    user = user_from_token(cred.credentials)
    mark(user=user)
    request.state.qa_org_id = user.org_id
    return user


def user_from_token(token: str) -> CurrentUser:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                            options={"require": ["sub", "org", "role", "ver", "iat", "exp"]})
        if "kind" in claims or not isinstance(claims["sub"], str):
            raise ValueError("sub: UUID 문자열 필요")
        user_id = UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        if isinstance(exc, jwt.ExpiredSignatureError):
            mark(result="expired")
        raise ApiError(401, "UNAUTHENTICATED") from None
    user = backend.users.get_user(user_id)
    if (user is None or not user.is_active or claims.get("ver") != user.token_version
            or claims.get("org") != str(user.org_id) or claims.get("role") != user.role):
        raise ApiError(401, "UNAUTHENTICATED")
    return CurrentUser(id=user.id, org_id=user.org_id, role=user.role)


def require_roles(*roles: Role):
    """역할이 다르면 403 FORBIDDEN_ROLE. 범위(기관·반·내 아이) 밖은 각 라우트가 404로 막는다."""

    def dependency(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN_ROLE")
        return user

    return dependency
