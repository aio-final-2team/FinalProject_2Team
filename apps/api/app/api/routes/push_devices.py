"""[제안] 휴대폰 알림을 받을 기기 토큰을 등록·해제해요(API 151·152)."""

from fastapi import APIRouter, Depends, Response

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.push_devices import PushDeviceIn, PushDeviceRemove
from app.core.auth import CurrentUser, require_roles

router = APIRouter(tags=["휴대폰 알림"])
ANYONE = require_roles("parent", "teacher", "director")


@router.put("/push/devices", status_code=204, responses=errors(401, 403, 422), summary="이 기기로 휴대폰 알림을 받아요")
def register(body: PushDeviceIn, user: CurrentUser = Depends(ANYONE)):
    backend.push_devices.register(user, body.token, body.platform)
    return Response(status_code=204)


@router.post("/push/devices/remove", status_code=204, responses=errors(401, 403, 422),
             summary="이 기기로 휴대폰 알림을 그만 받아요")
def remove(body: PushDeviceRemove, user: CurrentUser = Depends(ANYONE)):
    backend.push_devices.remove(user, body.token)
    return Response(status_code=204)
