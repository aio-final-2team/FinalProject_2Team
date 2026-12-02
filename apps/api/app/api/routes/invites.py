"""원장·담임의 초대에서 선생님 가입과 보호자 승인까지 이어줘요."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app import backend
from app.api.routes.auth import account_login
from app.api.schemas.auth import LoginOut
from app.api.schemas.common import errors
from app.api.schemas.invites import (
    InviteIn, InviteList, InviteResponse, JoinIn, JoinRequestList, JoinRequestResponse,
)
from app.core.account_auth import CurrentAccount, signup_account
from app.core.auth import CurrentUser, require_roles
from app.core.config import settings

router = APIRouter(tags=["초대·보호자 승인"])
staff = require_roles("director", "teacher")


@router.post("/invites", status_code=201, response_model=InviteResponse,
             response_model_exclude_none=True, responses=errors(401, 403, 404, 422))
def create(body: InviteIn, user: CurrentUser = Depends(staff)):
    row, code = backend.invites.create(user, body)
    return {"invite": row, "dev_code": code if settings.sms_provider == "mock" else None}


@router.get("/invites", response_model=InviteList, responses=errors(401, 403))
def listing(user: CurrentUser = Depends(staff)):
    return {"items": backend.invites.listing(user)}


@router.delete("/invites/{invite_id}", status_code=204, responses=errors(401, 403, 404, 409, 422))
def revoke(invite_id: UUID, user: CurrentUser = Depends(staff)):
    backend.invites.revoke(user, invite_id)
    return Response(status_code=204)


@router.post("/signup/join", status_code=201, response_model=LoginOut | JoinRequestResponse,
             responses={**errors(401, 403, 409, 422, 429), 202: {"model": JoinRequestResponse}})
def join(body: JoinIn, response: Response, account: CurrentAccount = Depends(signup_account)):
    user_id, request = backend.invites.join(account, body)
    if request:
        response.status_code = 202
        return {"join_request": request}
    return account_login(backend.accounts.get_account(account.id), user_id)


@router.get("/join-requests", response_model=JoinRequestList, responses=errors(401, 403))
def requests(user: CurrentUser = Depends(staff)):
    return {"items": backend.invites.requests(user)}


@router.post("/join-requests/{request_id}/approve", response_model=JoinRequestResponse,
             responses=errors(401, 403, 404, 409, 422))
def approve(request_id: UUID, user: CurrentUser = Depends(staff)):
    return {"join_request": backend.invites.decide(user, request_id, True)}


@router.post("/join-requests/{request_id}/reject", response_model=JoinRequestResponse,
             responses=errors(401, 403, 404, 409, 422))
def reject(request_id: UUID, user: CurrentUser = Depends(staff)):
    return {"join_request": backend.invites.decide(user, request_id, False)}
