"""스케줄 담당이 새 자료의 일정과 있던 일정 가운데 같은 행사 한 번을 가리키는 짝을 찾는다."""

from pathlib import Path

from pydantic import BaseModel, StrictBool, StrictInt, ValidationError

from agents.ask import MASKED, ask
from agents.llm import ModelError

PROMPT = Path(__file__).with_name("prompts") / "event_match.md"


class Pair(BaseModel):
    new: StrictInt
    old: StrictInt


class Answer(Pair):
    same: StrictBool


def _items(kind, items):
    if not isinstance(items, list):
        raise ModelError("짝 목록이 아니에요", format=True)
    for item in items[:500]:
        try:
            yield kind.model_validate(item)
        except ValidationError as error:
            raise ModelError("짝의 꼴이 틀려요", format=True) from error


def match(data, *, model=None):
    """같은 행사라고 답한 (새 번호, 있던 번호) 짝들."""
    answer = ask("자료 맞춰 보기", PROMPT.read_text(), data, MASKED, model=model)
    return {(pair.new, pair.old) for pair in _items(Pair, answer.get("same"))}


def confirm(data, pairs, *, model=None):
    """의심되는 짝을 한 부름으로 다시 묻는다. 같다고 답한 짝들."""
    data = dict(data, questions=[dict(new=new, old=old) for new, old in pairs])
    answer = ask("자료 맞춰 보기", PROMPT.read_text(), data, MASKED, model=model)
    cells = list(_items(Answer, answer.get("answers")))
    if len(cells) != len({(cell.new, cell.old) for cell in cells}):
        raise ModelError("한 짝에 답이 여러 개예요", format=True)
    return {(cell.new, cell.old) for cell in cells if cell.same} & set(pairs)
