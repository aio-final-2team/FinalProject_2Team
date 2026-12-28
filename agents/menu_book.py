"""스케줄 담당이 교직원 자료 한 판의 끼니와 번호 풀이를 읽는다."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, StringConstraints

from agents.ask import MASKED, ask

Meal = Literal["오전 간식", "점심", "오후 간식", "아침", "저녁"]
Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Number = Annotated[StrictInt, Field(ge=1, le=99)]
Marks = Annotated[str, StringConstraints(max_length=100)]
PROMPT = Path(__file__).with_name("prompts") / "menu_book.md"


class Row(BaseModel):
    day: date
    when: Word
    meal: Meal
    label: Word
    line: StrictInt
    foods: list[tuple[Word, Marks]] = Field(max_length=40)


class Reading(BaseModel):
    kinds: list[Literal["menu", "legend", "event", "closed"]] = Field(max_length=4)
    rows: list[Row] = Field(max_length=310)
    legend: list[tuple[Number, Word, StrictInt]] = Field(max_length=99)
    periods: list[tuple[date, date, list[Meal]]] = Field(max_length=12)
    other_dates: list[StrictInt] = Field(max_length=500)


def read(data, *, model=None):
    return Reading.model_validate(ask("원 자료 옮기기", PROMPT.read_text(), data, MASKED, model=model))
