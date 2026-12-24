"""휴대폰 알림을 받을 기기 토큰이에요."""

from typing import Literal

from pydantic import ConfigDict, Field

from app.api.schemas.base import BaseModel


class PushDeviceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=4096)
    platform: Literal["android"] = "android"


class PushDeviceRemove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=4096)
