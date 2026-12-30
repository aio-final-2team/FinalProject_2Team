"""1·2번 API: 로그인, 내 정보."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Response

from app.api.schemas.auth import (
    AccountOut, ChildOut, LoginIn, LoginOut, MeOut, PhoneStartIn, PhoneStartOut,
    PhoneVerifyIn, PhoneVerifyOut, SignupIn, SignupOut, SwitchIn, UserOut,
    KakaoAuthorizeOut, KakaoIn, KakaoLinkIn, KakaoUnlinkedOut, WithdrawIn, RefreshIn,
)
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, current_user, issue_token
from app.core.account_auth import (
    CurrentAccount, current_account, issue_account_token, issue_phone_token,
    read_kakao_link_token, read_phone_token, issue_kakao_link_token, withdrawal_account,
    advance_refresh_token, issue_refresh_token, read_refresh_token,
)
from app.core import access_log, kakao
from app.core.config import settings
from app.core.errors import ApiError
from app.core.consents import complete
from app.core.signup import normalize_phone
from app.core.users import hash_password, password_matches
from app import backend
from app.api.schemas.base import NulFreeString

router = APIRouter(tags=["인증"])


def _me(user) -> MeOut:
    classroom_ids = backend.users.classroom_ids_of(user.id) if user.role == "teacher" else []
    classrooms = (next((t["classrooms"] for t in backend.users.teachers_of(user.org_id) if t["id"] == user.id), [])
                  if user.role == "teacher" else [])
    children = backend.users.children_of(user.id) if user.role == "parent" else []
    names = backend.users.classroom_names({c.classroom_id for c in children})
    return MeOut(
        user=UserOut(id=user.id, role=user.role, display_name=user.display_name, org_id=user.org_id,
                     consents_complete=complete(user),
                     classroom_ids=classroom_ids, classrooms=classrooms),
        children=[ChildOut(id=c.id, display_name=c.display_name, classroom_id=c.classroom_id,
                           birth_date=getattr(c, "birth_date", None),
                           profile_photo=getattr(c, "profile_photo", None),
                           classroom_name=names.get(c.classroom_id)) for c in children],
        memberships=backend.accounts.memberships(user.account_id, user_id=user.id),
    )


def _account_view(account):
    return AccountOut(id=account.id, phone=account.phone, display_name=account.display_name)


def _user_login(user, successor=None) -> LoginOut:
    return LoginOut(access_token=issue_token(user), **_me(user).model_dump(), **issue_refresh_token(user, successor=successor))


def account_login(account, user_id=None, successor=None) -> LoginOut:
    memberships = backend.accounts.memberships(account.id)
    user_id = user_id or (memberships[0]["user_id"] if memberships else None)
    detail = {"user": None, "children": [], "memberships": memberships}
    access_token = None
    member = None
    if user_id:
        backend.accounts.select_membership(account.id, user_id)
        member = backend.users.get_user(user_id)
        detail = _me(member).model_dump()
        access_token = issue_token(member)
    if member is None:
        access_log.mark(account=account.id)
    return LoginOut(access_token=access_token, account_token=issue_account_token(account),
                    account=_account_view(account), **detail, **issue_refresh_token(member, account, successor))


@router.post("/auth/phone/start", status_code=202, response_model=PhoneStartOut,
             response_model_exclude_none=True, responses=errors(422, 429), summary="휴대폰 인증번호를 받아요")
def phone_start(body: PhoneStartIn):
    code = backend.accounts.start_phone(normalize_phone(body.phone))
    return PhoneStartOut(dev_code=code if settings.sms_provider == "mock" else None)


@router.post("/auth/phone/verify", response_model=PhoneVerifyOut, responses=errors(422, 429),
             summary="휴대폰 번호를 확인해요")
def phone_verify(body: PhoneVerifyIn):
    phone = normalize_phone(body.phone)
    backend.accounts.verify_phone(phone, body.code)
    return PhoneVerifyOut(phone_token=issue_phone_token(phone))


@router.post("/auth/signup", status_code=201, response_model=SignupOut, responses=errors(401, 409, 422),
             summary="확인한 번호로 가입해요")
def signup(body: SignupIn):
    phone = read_phone_token(body.phone_token)
    kakao = read_kakao_link_token(body.kakao_link_token) if body.kakao_link_token is not None else None
    if body.password is None and kakao is None:
        raise ApiError(422, "VALIDATION_FAILED", "비밀번호를 여덟 글자 이상 넣어 주세요.")
    account = backend.accounts.create_account(phone, body.display_name,
        hash_password(body.password) if body.password is not None else None, kakao["kakao_id"] if kakao else None)
    return SignupOut(account_token=issue_account_token(account), account=_account_view(account),
                     memberships=[], pending_invites=backend.accounts.pending_invites(phone))


@router.post("/auth/login", response_model=LoginOut, responses=errors(401, 422),
             summary="로그인, 토큰 발급 (FR-01)")
def login(body: LoginIn) -> LoginOut:
    try:
        phone = normalize_phone(body.login_id)
    except ApiError:
        phone = None
    if phone:
        account = backend.accounts.by_phone(phone)
        if not password_matches(account.password_hash if account else None, body.password):
            raise ApiError(401, "UNAUTHENTICATED", "아이디나 비밀번호가 맞지 않아요.")
        return account_login(account)
    user = backend.users.authenticate(body.login_id, body.password)
    if user is None:
        raise ApiError(401, "UNAUTHENTICATED", "아이디나 비밀번호가 맞지 않아요.")
    return _user_login(user)


@router.post("/auth/refresh", response_model=LoginOut, responses=errors(401, 422),
             summary="로그인을 유지할 토큰을 다시 받아요")
def refresh(body: RefreshIn) -> LoginOut:
    account, user, claims = read_refresh_token(body.refresh_token)
    successor = advance_refresh_token(body.refresh_token, claims, account, user)
    return account_login(account, user.id if user else None, successor) if account else _user_login(user, successor)


@router.post("/auth/switch", response_model=LoginOut, responses=errors(401, 404, 422),
             summary="내 다른 소속으로 들어가요")
def switch(body: SwitchIn, account: CurrentAccount = Depends(current_account)):
    return account_login(backend.accounts.get_account(account.id), body.user_id)


@router.get("/me", response_model=MeOut, responses=errors(401), summary="내 정보 (FR-01)")
def me(user: CurrentUser = Depends(current_user)) -> MeOut:
    detail = _me(backend.users.get_user(user.id))
    detail.org_phone = backend.onboarding.org_phone(user.org_id)
    return detail


@router.get("/auth/kakao/authorize-url", response_model=KakaoAuthorizeOut, responses=errors(422),
            summary="카카오 로그인 주소를 받아요")
def kakao_authorize(redirect_uri: Annotated[NulFreeString, Query(min_length=1, max_length=2048)]):
    return kakao.authorize_url(redirect_uri)


@router.post("/auth/kakao", response_model=LoginOut | KakaoUnlinkedOut, responses=errors(401, 422, 503),
             summary="카카오로 로그인해요")
def kakao_login(body: KakaoIn):
    identity = kakao.identity(body.code, body.redirect_uri, body.state)
    account = backend.accounts.by_kakao(identity["kakao_id"])
    if account:
        return account_login(account)
    access_log.mark(result="unlinked")
    return KakaoUnlinkedOut(kakao_link_token=issue_kakao_link_token(**identity), nickname=identity["nickname"])


@router.post("/me/kakao", status_code=204, responses=errors(401, 409, 422), summary="내 계정에 카카오를 연결해요")
def link_kakao(body: KakaoLinkIn, account: CurrentAccount = Depends(current_account)):
    identity = read_kakao_link_token(body.kakao_link_token)
    backend.accounts.link_kakao(account.id, identity["kakao_id"])
    return Response(status_code=204)


@router.delete("/me/kakao", status_code=204, responses=errors(401, 409), summary="카카오 연결을 해제해요")
def unlink_kakao(account: CurrentAccount = Depends(current_account)):
    backend.accounts.unlink_kakao(account.id)
    return Response(status_code=204)


@router.delete("/me", status_code=204, responses=errors(401, 409, 422), summary="모든 소속에서 탈퇴해요")
def withdraw(body: WithdrawIn | None = Body(default=None), account: CurrentAccount = Depends(withdrawal_account)):
    backend.accounts.withdraw(account.id, body.password if body else None)
    return Response(status_code=204)
