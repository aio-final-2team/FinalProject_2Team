"""원장이 원을 열고 반·선생님·원아 명단을 준비해요."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app import backend
from app.api.schemas.base import NulFreeString
from app.api.routes.auth import account_login
from app.api.schemas.auth import LoginOut
from app.api.schemas.common import errors
from app.api.schemas.onboarding import (
    ChildIn, ChildPatch, ChildResponse, ClassroomIn, ClassroomResponse, DirectoryList,
    DirectorIn, OrgPhone, StaffIn, StaffResponse,
)
from app.core.account_auth import CurrentAccount, current_account, signup_account
from app.core.auth import CurrentUser, require_roles

router = APIRouter(tags=["가입·원 명단"])


@router.get("/directory/orgs", response_model=DirectoryList, responses=errors(401, 422))
def directory(q: Annotated[NulFreeString, Query(max_length=100)] = "",
              region: Annotated[NulFreeString, Query(max_length=100)] = "",
              limit: int = Query(20, ge=1, le=20), account: CurrentAccount = Depends(current_account)):
    return {"items": backend.onboarding.directory(q.strip(), region.strip(), limit)}


@router.post("/signup/director", status_code=201, response_model=LoginOut, responses=errors(401, 404, 409, 422, 503))
def director(body: DirectorIn, account: CurrentAccount = Depends(signup_account)):
    user_id = backend.onboarding.open_director(account, body)
    return account_login(backend.accounts.get_account(account.id), user_id)


@router.put("/organization/phone", response_model=OrgPhone, responses=errors(401, 403, 422), summary="원 대표 전화번호 적기")
def org_phone(body: OrgPhone, user: CurrentUser = Depends(require_roles("director"))):
    return {"phone": backend.onboarding.set_org_phone(user, body.phone)}


@router.post("/classrooms", status_code=201, response_model=ClassroomResponse, responses=errors(401, 403, 409, 422))
def classroom(body: ClassroomIn, user: CurrentUser = Depends(require_roles("director"))):
    return {"classroom": backend.onboarding.create_classroom(user, body)}


@router.put("/classrooms/{classroom_id}/staff/{user_id}", response_model=StaffResponse, responses=errors(401, 403, 404, 422))
def assign_staff(classroom_id: UUID, user_id: UUID, body: StaffIn,
                 user: CurrentUser = Depends(require_roles("director"))):
    return {"staff": backend.onboarding.assign_staff(user, classroom_id, user_id, body.is_homeroom)}


@router.delete("/classrooms/{classroom_id}/staff/{user_id}", status_code=204, responses=errors(401, 403, 404, 422))
def remove_staff(classroom_id: UUID, user_id: UUID, user: CurrentUser = Depends(require_roles("director"))):
    backend.onboarding.remove_staff(user, classroom_id, user_id)
    return Response(status_code=204)


@router.post("/children", status_code=201, response_model=ChildResponse, responses=errors(401, 403, 404, 422))
def child(body: ChildIn, user: CurrentUser = Depends(require_roles("director", "teacher"))):
    return {"child": backend.onboarding.create_child(user, body)}


@router.patch("/children/{child_id}", response_model=ChildResponse, responses=errors(401, 403, 404, 422))
def patch_child(child_id: UUID, body: ChildPatch, user: CurrentUser = Depends(require_roles("director", "teacher"))):
    return {"child": backend.onboarding.patch_child(user, child_id, body)}
