"""교직원 운행 입력과 보호자의 우리 정류장 안내예요."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.api.schemas.base import BaseModel


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Literal["inbound", "outbound"]


class PositionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class StopOut(PositionIn):
    id: UUID
    name: str
    stop_order: int


class RunOut(BaseModel):
    id: UUID
    route_id: UUID
    direction: Literal["inbound", "outbound"]
    status: Literal["running", "ended"]
    started_at: datetime
    ended_at: datetime | None
    stop_arrivals: dict[UUID, datetime]


class RunningOut(RunOut):
    mine: bool


class RouteOut(BaseModel):
    id: UUID
    name: str
    stops: list[StopOut]
    running: RunningOut | None = None


class RoutesOut(BaseModel):
    items: list[RouteOut]


class BusInactive(BaseModel):
    running: Literal[False]


class BusActive(BaseModel):
    running: Literal[True]
    remaining_stop_count: int
    estimated_arrival_at: datetime | None
    last_position_at: datetime | None
    status: Literal["awaiting_position", "running", "arrived", "stale"]
