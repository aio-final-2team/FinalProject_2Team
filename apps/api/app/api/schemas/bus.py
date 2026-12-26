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


class BusWaitingStop(BaseModel):
    """운행 전에 보여 주는 정류장 하나. 시각·좌표·정류장 ID·누가 타는지는 주지 않아요."""
    name: str
    mine: bool = Field(description="우리 아이가 타고 내리는 정류장")


class BusInactive(BaseModel):
    running: Literal[False]
    stops: list[BusWaitingStop] = Field(description="아이가 다음에 탈 운행의 순서대로 놓은 정류장. 타는 노선이 없으면 빈 목록")


class BusLineStop(BaseModel):
    """운행 순서대로 놓은 정류장 하나. 좌표·정류장 ID·누가 타는지는 주지 않아요."""
    name: str
    arrived_at: datetime | None
    estimated_arrival_at: datetime | None = Field(description="도착했으면 도착 시각, 아니면 예정 시각. 우리 정류장 값은 바깥 estimated_arrival_at과 같아요.")
    mine: bool = Field(description="우리 아이가 타고 내리는 정류장")


class BusActive(BaseModel):
    running: Literal[True]
    remaining_stop_count: int
    estimated_arrival_at: datetime | None
    last_position_at: datetime | None
    status: Literal["awaiting_position", "running", "arrived", "stale"]
    direction: Literal["inbound", "outbound"]
    stops: list[BusLineStop]
    progress: float | None = Field(description="정류장 번호(0부터)로 센 버스 자리. 1.4 = 둘째와 셋째 정류장 사이 40%. "
                                   "뒤로 가지 않고, 다음 정류장에 도착 표시가 나기 전에는 그 정류장을 넘지 않아요. 위치를 아직 못 받았으면 null")
