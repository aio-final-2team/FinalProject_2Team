"""카카오 인가 주소와 회원번호·닉네임을 가져오는 공통 입구예요."""

import secrets
from urllib.parse import urlencode

import httpx

from app.core.account_auth import issue_scoped_token, read_scoped_token
from app.core.config import settings
from app.core.errors import ApiError
from app.core.request_id import log_failure

AUTHORIZE_URL = "https://kauth.kakao.com/oauth/authorize"
TOKEN_URL = "https://kauth.kakao.com/oauth/token"
USER_URL = "https://kapi.kakao.com/v2/user/me"


def check_redirect(redirect_uri: str) -> None:
    if redirect_uri not in settings.kakao_redirect_uris:
        raise ApiError(422, "VALIDATION_FAILED", "허용된 로그인 주소를 써 주세요.")


def authorize_url(redirect_uri: str) -> dict:
    check_redirect(redirect_uri)
    state = issue_scoped_token("kakao_state", 10, redirect_uri=redirect_uri, nonce=secrets.token_urlsafe(16))
    return {"state": state, "authorize_url": AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code", "client_id": settings.kakao_rest_api_key or "mock",
        "redirect_uri": redirect_uri, "state": state})}


def identity(code: str, redirect_uri: str, state: str, *, http=None) -> dict:
    check_redirect(redirect_uri)
    claims = read_scoped_token(state, "kakao_state", "redirect_uri", "nonce")
    if claims["redirect_uri"] != redirect_uri:
        raise ApiError(401, "UNAUTHENTICATED")
    if settings.kakao_provider == "mock":
        pieces = code.split(":", 2)
        if len(pieces) != 3 or pieces[0] != "mock" or not pieces[1] or not pieces[2]:
            raise ApiError(401, "KAKAO_AUTH_FAILED", "카카오 로그인 코드를 확인해 주세요.")
        return {"kakao_id": pieces[1], "nickname": pieces[2]}
    try:
        client = http or httpx
        response = client.post(TOKEN_URL, timeout=10, data={
            "grant_type": "authorization_code", "client_id": settings.kakao_rest_api_key,
            "client_secret": settings.kakao_client_secret, "redirect_uri": redirect_uri, "code": code})
        response.raise_for_status()
        access_token = response.json()["access_token"]
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("카카오 토큰이 비어 있어요.")
        response = client.get(USER_URL, timeout=10, headers={"Authorization": "Bearer " + access_token})
        response.raise_for_status()
        data = response.json()
        nickname = data["kakao_account"]["profile"]["nickname"]
        if type(data["id"]) is not int or data["id"] <= 0 or not isinstance(nickname, str) or not nickname:
            raise ValueError("회원번호와 닉네임이 필요해요.")
        return {"kakao_id": str(data["id"]), "nickname": nickname}
    except httpx.HTTPStatusError as exc:
        log_failure(exc, "kakao")
        if exc.response.status_code in (400, 401):
            raise ApiError(401, "KAKAO_AUTH_FAILED", "카카오 로그인을 다시 해 주세요.") from None
        raise ApiError(503, "KAKAO_UNAVAILABLE", "카카오 로그인이 잠시 어려워요.") from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        log_failure(exc, "kakao")
        raise ApiError(503, "KAKAO_UNAVAILABLE", "카카오 로그인이 잠시 어려워요.") from None
