"""계정·번호 확인·카카오 연결 토큰과 계정 인증을 맡아요."""

import hashlib
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
import jwt
from pydantic import BaseModel

from app import backend
from app.core.auth import _bearer, current_user
from app.core.access_log import mark
from app.core.config import settings
from app.core.errors import ApiError
from app.core.signup import normalize_phone


class CurrentAccount(BaseModel):
    id: UUID
    phone: str
    display_name: str


def issue_scoped_token(kind: str, minutes: int, **claims) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({**claims, "kind": kind, "iat": int(now.timestamp()),
                       "exp": int((now + timedelta(minutes=minutes)).timestamp())},
                      settings.jwt_secret, algorithm="HS256")


def read_scoped_token(token: str, kind: str, *required: str) -> dict:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                            options={"require": ["kind", "iat", "exp", *required]})
        if claims["kind"] != kind:
            raise ValueError("토큰 종류가 달라요.")
        return claims
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        if isinstance(exc, jwt.ExpiredSignatureError):
            mark(result="expired")
        raise ApiError(401, "UNAUTHENTICATED") from None


def issue_account_token(account) -> str:
    return issue_scoped_token("account", 60, sub=str(account.id), ver=account.token_version)


REFRESH_GRACE = timedelta(seconds=60)  # 응답이 끊기거나 탭 두 개가 동시에 와도 이 안에서는 다시 받아 줘요


def _refresh_row(token_id, family, user, account, expires_at):
    return dict(id=token_id, family_id=family, user_id=user.id if user else None, account_id=account.id if account else None,
                org_id=user.org_id if user else None, expires_at=expires_at)


def issue_refresh_token(user=None, account=None, successor=None) -> dict:
    """successor=(토큰 번호, 묶음)이면 회전으로 이어받은 토큰이고, 없으면 로그인으로 새 묶음을 시작해요."""
    claims = {"sub": str(user.id), "ver": user.token_version} if user else {}
    if account:
        claims.update(account_id=str(account.id), account_ver=account.token_version)
    if successor is None:
        successor = (str(uuid4()), str(uuid4()))
        backend.refresh_tokens.add(_refresh_row(
            successor[0], successor[1], user, account,
            datetime.now(timezone.utc) + timedelta(days=settings.jwt_refresh_ttl_days + 1)))
    claims.update(jti=successor[0], fam=successor[1])
    token = issue_scoped_token("refresh", settings.jwt_refresh_ttl_days * 24 * 60, **claims)
    expires = read_scoped_token(token, "refresh")["exp"]
    return {"refresh_token": token, "refresh_expires_at": datetime.fromtimestamp(expires, timezone.utc)}


def advance_refresh_token(token: str, claims: dict, account, user):
    """재발급 토큰을 한 번 쓰고 다음 토큰 번호를 돌려줘요. 이미 쓴 토큰은 이어받은 토큰이 아직 안 쓰였거나
    60초 안이면 같은 번호로 다시 내주고, 이어받은 토큰이 이미 쓰였는데 한참 뒤 다시 오면 그 로그인 묶음을 끊어요.
    배포 전에 받은 토큰(번호 없음)은 글자의 sha256을 번호로 써서 첫 한 번을 받아 줘요."""
    key = claims.get("jti") or hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    result = None
    with backend.refresh_tokens.session() as rows:
        row = rows.lock(key)
        if row is None:
            rows.insert(_refresh_row(key, str(claims.get("fam") or uuid4()), user, account,
                                     datetime.fromtimestamp(claims["exp"], timezone.utc)))
            row = rows.lock(key)
        family = str(row["family_id"])
        if row["revoked_at"] is None:
            if row["used_at"] is None:
                following = str(uuid4())
                rows.insert(_refresh_row(following, family, user, account,
                                         now + timedelta(days=settings.jwt_refresh_ttl_days + 1)))
                rows.use(key, now, following)
                result = (following, family)
            else:
                follower = rows.lock(row["replaced_by"]) if row["replaced_by"] else None
                if follower and follower["revoked_at"] is None and (follower["used_at"] is None or now - row["used_at"] <= REFRESH_GRACE):
                    result = (follower["id"], family)
        if result:
            rows.purge(now)
        else:
            rows.revoke(family, now)
    if result is None:
        mark(result="refresh_reuse")
        raise ApiError(401, "UNAUTHENTICATED")
    return result


def read_refresh_token(token: str):
    claims = read_scoped_token(token, "refresh")
    try:
        account_id = UUID(claims["account_id"]) if "account_id" in claims else None
        user_id = UUID(claims["sub"]) if "sub" in claims else None
    except (ValueError, TypeError, AttributeError):
        raise ApiError(401, "UNAUTHENTICATED") from None
    account = backend.accounts.get_account(account_id) if account_id else None
    user = backend.users.get_user(user_id) if user_id else None
    if (not (account_id or user_id)
            or (account_id and (account is None or not account.is_active or account.phone is None
                or type(claims.get("account_ver")) is not int or claims["account_ver"] != account.token_version))
            or (user_id and (user is None or not user.is_active
                or type(claims.get("ver")) is not int or claims["ver"] != user.token_version))
            or (account_id and user_id and user.account_id != account_id)):
        raise ApiError(401, "UNAUTHENTICATED")
    return account, user, claims


def issue_phone_token(phone: str) -> str:
    return issue_scoped_token("phone", 15, phone=normalize_phone(phone))


def read_phone_token(token: str) -> str:
    value = read_scoped_token(token, "phone", "phone")["phone"]
    try:
        if not isinstance(value, str) or normalize_phone(value) != value:
            raise ValueError("정규화한 번호가 필요해요.")
    except (ApiError, ValueError):
        raise ApiError(401, "UNAUTHENTICATED")
    return value


def issue_kakao_link_token(kakao_id: str, nickname: str) -> str:
    return issue_scoped_token("kakao_link", 15, kakao_id=kakao_id, nickname=nickname)


def read_kakao_link_token(token: str) -> dict:
    claims = read_scoped_token(token, "kakao_link", "kakao_id", "nickname")
    if any(not isinstance(claims[key], str) or not claims[key] for key in ("kakao_id", "nickname")):
        raise ApiError(401, "UNAUTHENTICATED")
    return {key: claims[key] for key in ("kakao_id", "nickname")}


def current_account(request: Request,
                    cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentAccount:
    if cred is None:
        raise ApiError(401, "UNAUTHENTICATED")
    # 서명 검증 뒤 종류를 골라요. 소속 토큰은 기존 검사(판·원·역할)를 모두 거쳐요.
    try:
        claims = jwt.decode(cred.credentials, settings.jwt_secret, algorithms=["HS256"],
                            options={"require": ["sub", "ver", "iat", "exp"]})
        if claims.get("kind") == "account":
            account_id = UUID(claims["sub"])
            if type(claims["ver"]) is not int:
                raise ValueError("계정 판은 정수예요.")
        elif "kind" in claims:
            raise ValueError("계정 또는 소속 토큰이 필요해요.")
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        if isinstance(exc, jwt.ExpiredSignatureError):
            mark(result="expired")
        raise ApiError(401, "UNAUTHENTICATED") from None
    if "kind" not in claims:
        user = current_user(request, cred)
        membership = backend.users.get_user(user.id)
        account_id = membership.account_id if membership else None
    account = backend.accounts.get_account(account_id) if account_id else None
    if (account is None or not account.is_active or account.phone is None
            or (claims.get("kind") == "account" and claims["ver"] != account.token_version)):
        raise ApiError(401, "UNAUTHENTICATED")
    return CurrentAccount(id=account.id, phone=account.phone, display_name=account.display_name)


def signup_account(account: CurrentAccount = Depends(current_account),
                   cred: HTTPAuthorizationCredentials = Depends(_bearer)) -> CurrentAccount:
    """새 소속을 여는 가입 단계는 계정 토큰으로만 진행해요."""
    read_scoped_token(cred.credentials, "account", "sub", "ver")
    return account


def withdrawal_account(request: Request,
                       cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentAccount:
    try:
        return current_account(request, cred)
    except ApiError as error:
        if error.status == 401 and cred is not None:
            user = current_user(request, cred)
            if backend.users.get_user(user.id).account_id is None:
                raise ApiError(409, "DEMO_ACCOUNT", "시연 계정은 탈퇴할 수 없어요.") from None
        raise
