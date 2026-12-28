"""스케줄 담당이 교직원 자료 한 판의 끼니와 번호 풀이를 읽는다."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, StrictInt, StringConstraints, ValidationError

from agents.ask import MASKED, ask
from agents.llm import ModelError

Meal = Literal["오전 간식", "점심", "오후 간식", "아침", "저녁"]
Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Number = Annotated[StrictInt, Field(ge=1, le=99)]
Marks = Annotated[str, StringConstraints(max_length=100)]
# 날짜 번호 자리에 입력에 있던 [번호, 줄, 글자]를 통째로 옮겨 적기도 한다. 같은 날짜를 가리켜서 번호만 쓴다.
Ref = Annotated[StrictInt, BeforeValidator(lambda v: v[0] if isinstance(v, (list, tuple)) and v else v)]
PROMPT = Path(__file__).with_name("prompts") / "menu_book.md"


class Row(BaseModel):
    day: date
    when: Word
    meal: Meal
    label: Word
    line: StrictInt
    foods: list[tuple[Word, Marks]] = Field(max_length=40)


class Period(BaseModel):
    """대괄호를 겹쳐 적게 하면 닫다가 어긋나는 답이 있어서 이름 붙은 칸으로 받는다."""
    first: date
    last: date
    meals: list[Meal]


class Reading(BaseModel):
    kinds: list[Literal["menu", "legend", "event", "closed"]] = Field(max_length=4)
    rows: list[Row] = Field(max_length=310)
    legend: list[tuple[Number, Word, StrictInt]] = Field(max_length=99)
    periods: list[Period] = Field(max_length=12)
    other_dates: list[Ref] = Field(max_length=500)


def misshapen(error):
    """답의 꼴만 어긋났을 때 그 칸과 까닭, 적었던 값. 연결이 끊긴 것처럼 다시 물어도 소용없는 실패는 빈 목록이다."""
    if isinstance(error, ValidationError):
        return [[".".join(map(str, e["loc"])), e["msg"], str(e["input"])[:100]] for e in error.errors()][:20]
    return [["", str(error), ""]] if isinstance(error, ModelError) and error.format else []


def read(data, *, model=None, problems=()):
    """problems는 앞 답에서 꼴이나 원문과 어긋난 칸이다. 한 번 더 물을 때만 같이 보낸다."""
    if problems:
        data = dict(data, wrong_cells=problems)
    return Reading.model_validate(ask("원 자료 옮기기", PROMPT.read_text(), data, MASKED, model=model))
