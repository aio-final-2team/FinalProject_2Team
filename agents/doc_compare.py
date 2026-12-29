"""스케줄 담당이 새 자료와 쓰고 있는 자료를 맞춰 보고 서로 다른 말을 하는 곳을 찾는다."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints, ValidationError

from agents.ask import MASKED, ask
from agents.llm import ModelError

Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PROMPT = Path(__file__).with_name("prompts") / "doc_compare.md"


class Cell(BaseModel):  # 대괄호를 겹쳐 쓰게 하면 닫다가 답이 깨진다. 칸마다 이름을 붙인다
    line: StrictInt
    value: Word


Cells = Annotated[list[Cell], Field(min_length=1, max_length=60)]


class Difference(BaseModel):
    what: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    new: Cells
    old: Cells
    closed: StrictBool = True  # 빠지면 원장만 고르게 한다


def compare(data, *, model=None, problems=()):
    """(엇갈린 곳들, 꼴이 어긋난 칸 [위치, 까닭, 적었던 값]들). problems는 앞 답에서 어긋난 칸이고 한 번 더 물을 때만 보낸다."""
    if problems:
        data = dict(data, wrong_cells=problems)
    try:
        items = ask("자료 맞춰 보기", PROMPT.read_text(), data, MASKED, model=model).get("conflicts")
    except ModelError as error:
        if not error.format:  # 연결이 끊긴 것은 다시 물어도 소용없다
            raise
        return [], [["", str(error), ""]]
    if not isinstance(items, list):
        return [], [["conflicts", "목록이 아니다", str(items)[:100]]]
    found, wrong = [], []
    for i, item in enumerate(items[:100]):
        try:
            found.append(Difference.model_validate(item))
        except ValidationError as error:  # 한 항목의 꼴이 틀려도 나머지는 살린다
            wrong += [[".".join(map(str, ("conflicts", i, *e["loc"]))), e["msg"], str(e["input"])[:100]]
                      for e in error.errors()]
    return found, wrong
