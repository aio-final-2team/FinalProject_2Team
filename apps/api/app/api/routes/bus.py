"""동승 선생님은 운행하고 보호자는 우리 정류장 도착 안내를 봐요."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.bus import BusActive, BusInactive, PositionIn, RoutesOut, RunOut, StartIn
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, current_user

router = APIRouter(tags=["통학버스"], responses=errors(401, 403, 404, 409, 422))


@router.get("/bus/routes", response_model=RoutesOut)
def routes(user: CurrentUser = Depends(current_user)):
    return backend.bus.routes(user)


@router.post("/bus/routes/{route_id}/runs", response_model=RunOut, status_code=201)
def start(route_id: UUID, body: StartIn, user: CurrentUser = Depends(current_user)):
    return backend.bus.start(user, route_id, body.direction)


@router.post("/bus/runs/{run_id}/positions", response_model=RunOut)
def position(run_id: UUID, body: PositionIn, user: CurrentUser = Depends(current_user)):
    return backend.bus.update(user, run_id, body)


@router.post("/bus/runs/{run_id}/end", response_model=RunOut)
def end(run_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.bus.update(user, run_id)


@router.get("/children/{child_id}/bus", response_model=BusActive | BusInactive)
def child(child_id: UUID, user: CurrentUser = Depends(current_user)):
    return backend.bus.child(user, child_id)
