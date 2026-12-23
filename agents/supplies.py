"""알림장 '준비물' 줄을 보호자가 바로 알아듣는 글로 다듬어요. 입력 한 번에 원문 줄마다 한 번만 불러요.

선생님이 쓴 줄은 문장으로만 다듬고, 통신문 줄은 보호자가 챙길 것과 그 물건에 딸린 안내만 남겨요.
코드는 사실만 지켜요. 답의 숫자는 모두 원문에 있어야 하고, 선생님 줄은 원문의 숫자도 모두 남아야 해요(개수까지).
실패하면 ValueError나 ModelError를 올려요. 원문을 그대로 쓸지 정하는 건 부른 쪽이에요.
"""

import re
from collections import Counter
from pathlib import Path

from agents.ask import ask
from agents.llm import feature

PROMPT = Path(__file__).parent / "prompts" / "supplies.md"
NUMBER = re.compile(r"\d+")


def numbers(text):
    """같은 숫자가 몇 번 나오는지까지 세요. 원문의 "3개"를 한 번 더 붙이면 새 수량이에요."""
    return Counter(int(n) for n in NUMBER.findall(text))


@feature("준비물 쓰기")
def polish(kind, value, about, *, model=None):
    """다듬은 글을 돌려줘요. 통신문에 챙길 것이 없으면 None이에요."""
    if kind not in ("teacher_input", "document"):
        raise ValueError("준비물 출처가 달라요")
    reply = ask("준비물 쓰기", PROMPT.read_text(encoding="utf-8"), {"kind": kind, "text": value}, about, model=model)
    text = reply.get("text") if isinstance(reply, dict) else None
    if not isinstance(text, str):
        raise ValueError("준비물 답 모양이 달라요")
    if kind == "document" and reply.get("needed") is False:
        return None
    text = text.strip()
    if not text or kind == "document" and reply.get("needed") is not True:
        raise ValueError("준비물 답이 비었어요")
    if not numbers(text) <= numbers(value) or kind == "teacher_input" and numbers(value) - numbers(text):
        raise ValueError("준비물 숫자가 원문과 달라요")
    return text
