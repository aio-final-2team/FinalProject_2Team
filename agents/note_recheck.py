"""알림장에서 놓치면 안 되는 문장만 '알림장 검사' 자리에 예/아니요로 다시 물어요.

무엇을 물을지(질문)는 agents/prompts/note_recheck.md에 있고, 어떤 문장을 물을지는 부르는 쪽이 정해요.
쉬는 날은 달력이, 다른 아이는 명부와 겹치는 글자가, 돌봄 메모는 빈 아이 줄이 의심을 걸어요. 뜻은 AI가 정해요.
답을 못 받으면 ModelError를 올려요. 부른 쪽은 통과시키지 말고 선생님 확인으로 넘겨야 해요.
"""

import re
from pathlib import Path

from agents.llm import ModelError, row_number, twice

PROMPT = Path(__file__).parent / "prompts" / "note_recheck.md"


def sentences(text):
    """문장으로 나눠요. 나눈 글은 모두 원문에 그대로 있는 글자예요."""
    return [s for part in re.split(r"\n+|(?<=[.!?…~。])\s+", text or "") if (s := part.strip())]


def judge(question, items, facts, send):
    """items는 문장이나 {text, line}이에요. 순서대로 True·False·None(글만으로는 모름)을 돌려줘요."""
    prompt = PROMPT.read_text(encoding="utf-8")
    head, *sections = re.split(r"(?m)^(?=## )", prompt)
    system = head + next(s for s in sections if s.startswith(f"## 질문: {question}\n")) + sections[-1]
    rows = [{"no": no, **(item if isinstance(item, dict) else {"text": item})} for no, item in enumerate(items, 1)]
    return twice(lambda: _answers(send(system, {"facts": facts, "sentences": rows}), len(rows)))


def _answers(reply, count):
    rows = reply.get("answers") if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        raise ModelError("답 목록이 없어요", format=True)
    found = {}
    for row in rows:
        no = row_number(row.get("no")) if isinstance(row, dict) else None
        if no in found or no not in range(1, count + 1) or not isinstance(row.get("answer", ""), bool | None):
            raise ModelError("답 번호나 값이 틀렸어요", format=True)
        found[no] = row["answer"]
    if len(found) != count:
        raise ModelError("답이 빠졌어요", format=True)
    return [found[no] for no in range(1, count + 1)]


def hide_names(texts, others, protected=()):
    """다른 아이 이름과 글자가 겹치는 자리를 [가림n]으로 바꿔요. 겹치는 글자가 없는 문장은 None이에요.

    이 아이 이름은 두고, 그 안에 든 짧은 이름은 세지 않아요. 사람 이름인지 보통 낱말인지는 여기서 정하지 않아요.
    """
    own = {name for name in protected if name} - set(others)
    names = sorted({*filter(None, others), *own}, key=lambda name: (-len(name), name))
    if not names:
        return [None] * len(texts)
    pattern, tokens = re.compile("|".join(map(re.escape, names))), {}

    def mark(match):
        return match[0] if match[0] in own else tokens.setdefault(match[0], f"[가림{len(tokens) + 1}]")

    return [hidden if (hidden := pattern.sub(mark, text)) != text else None for text in texts]
