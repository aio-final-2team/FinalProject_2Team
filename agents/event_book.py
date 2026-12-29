"""스케줄 담당이 자료 한 판에 적힌 행사와 쉬는 날을 읽고, 이름과 날짜의 짝이 헷갈리는 줄만 다시 본다."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints, ValidationError

from agents.ask import MASKED, ask
from agents.llm import ModelError

Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
PROMPTS = Path(__file__).with_name("prompts")


class Event(BaseModel):
    id: StrictInt
    name: Word
    name_line: StrictInt | None = None
    kind: Literal["event", "period", "closed"]
    first: date
    when: Word
    when_line: StrictInt | None = None
    last: date | None = None
    last_text: Short = ""
    weekdays: list[Literal["월", "화", "수", "목", "금", "토", "일"]] = Field(default=[], max_length=7)


class EventDate(BaseModel):
    ref: StrictInt
    id: StrictInt


class Answer(BaseModel):
    id: StrictInt
    yes: StrictBool


class Weekly(BaseModel):
    id: StrictInt
    special: StrictBool | None


def _items(kind, items, where):
    """(꼴이 맞는 항목들, 어긋난 칸들). 한 항목의 꼴이 틀려도 나머지는 살린다."""
    if not isinstance(items, list):
        return [], [[where, "목록이 아니다", str(items)[:100]]]
    found, wrong = [], []
    for i, item in enumerate(items[:500]):
        try:
            found.append(kind.model_validate(item))
        except ValidationError as error:
            wrong += [[".".join(map(str, (where, i, *e["loc"]))), e["msg"], str(e["input"])[:100]] for e in error.errors()]
    return found, wrong


def read(data, *, model=None, problems=(), images=()):
    """(행사들, {날짜 번호: 행사 번호 또는 None}, 어긋난 칸 [위치, 까닭, 적었던 값]들). problems는 한 번 더 물을 때만 보낸다."""
    if problems:
        data = dict(data, wrong_cells=problems)
    try:
        answer = _ask("event_book.md", data, model, images)
    except ModelError as error:
        if not error.format:
            raise
        return [], {}, [["", str(error), ""]]
    events, wrong = _items(Event, answer.get("events"), "events")
    linked, more = _items(EventDate, answer.get("event_dates", []), "event_dates")
    seen = {}
    for key, ref, value in [("event_dates", c.ref, c.id) for c in linked] + [
            (key, n, None) for key in ("other_dates", "not_dates") for n in answer.get(key) or [] if type(n) is int]:
        seen.setdefault(ref, set()).add((key, value))
    more += [[f"date_refs {n}", "같은 날짜 번호에 서로 다른 답이 있어요", str(values)] for n, values in seen.items() if len(values) > 1]
    dates = {n: None for key in ("other_dates", "not_dates") for n in answer.get(key) or [] if type(n) is int}
    return events, {n: v for n, v in (dates | {c.ref: c.id for c in linked}).items() if len(seen[n]) == 1}, wrong + more


def confirm(questions, *, lines, model=None):
    """예라고 답한 질문 번호들."""
    answer = ask("원 자료 옮기기", (PROMPTS / "event_pair.md").read_text(), {"lines": lines, "questions": questions}, MASKED, model=model)
    cells = _items(Answer, answer.get("answers"), "answers")[0]
    return {c.id for c in cells if c.yes} - {c.id for c in cells if not c.yes}


def special(weekly, *, listed, lines, model=None, images=()):
    """{번호: 그 기간에 따로 마련한 일인지}. 늘 하는 생활이면 False이고, 모르거나 답이 엇갈린 일은 없다."""
    answer = _ask("event_weekly.md", {"lines": lines, "listed": listed, "weekly": weekly}, model, images)
    found = {}
    for cell in _items(Weekly, answer.get("answers"), "answers")[0]:
        found.setdefault(cell.id, set()).add(cell.special)
    return {n: values.pop() for n, values in found.items() if len(values) == 1 and None not in values}

def _ask(prompt, data, model, images):
    system = (PROMPTS / prompt).read_text()
    if images and prompt == "event_book.md":
        system += "\n" + (PROMPTS / "event_book_images.md").read_text().strip()
    return ask("원 자료 옮기기", system, data, MASKED, model=model, **({"images": images} if images else {}))
