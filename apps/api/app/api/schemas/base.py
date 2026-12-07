"""문자열의 저장 가능 여부와 필수 글의 빈 값을 한 규칙으로 검사해요."""
from typing import Annotated, ClassVar

from pydantic import BaseModel as PydanticModel, BeforeValidator, field_validator, model_validator


def reject_nul(value):
    if isinstance(value, str) and "\x00" in value:
        raise ValueError("글에 사용할 수 없는 문자가 있어요")
    if isinstance(value, dict):
        for key, item in value.items():
            reject_nul(key)
            reject_nul(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            reject_nul(item)
    return value


NulFreeString = Annotated[str, BeforeValidator(reject_nul)]


class BaseModel(PydanticModel):
    validate_nonblank: ClassVar[bool] = True

    @model_validator(mode="before")
    @classmethod
    def storable_strings(cls, value):
        reject_nul(value)
        return value

    @field_validator("*")
    @classmethod
    def meaningful_required_text(cls, value, info):
        minimum = any((getattr(m, "min_length", None) or 0) > 0
                      for m in cls.model_fields[info.field_name].metadata)
        if cls.validate_nonblank and minimum and isinstance(value, str) and not value.strip():
            raise ValueError("공백만 쓸 수 없어요")
        return value
