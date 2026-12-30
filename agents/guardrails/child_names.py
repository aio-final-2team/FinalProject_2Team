"""이름별 자리표는 모델 호출 안에서만 쓰고 반환값을 검사 전에 복원한다."""

import json
import re
from collections import Counter
from pathlib import Path

from agents.guardrails.sensitive import is_reference_key
from agents.llm import ModelError, reply_check

PROMPT = Path(__file__).parents[1] / "prompts" / "masked_names.md"


def _text(value, transform):
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, (list, tuple)):
        return [_text(item, transform) for item in value]
    if isinstance(value, dict):
        return {key: item if is_reference_key(key) else _text(item, transform) for key, item in value.items()}
    return value


class NameModel:
    """원문·참조 ID를 보존하고 호출마다 독립된 이름 대응표를 사용한다."""

    def __init__(self, model, names, *, protected=(), family=(), note=False):
        self.model, self.names, self.protected, self.family, self.note = model, names, protected, family, note

    def json(self, system, user):
        from app.core.memory_rules import mask_child_names

        if not any(n and n not in self.protected for n in self.names):
            return self.model.json(system, user)
        data = json.loads(user)
        original = system + json.dumps(data, ensure_ascii=False)
        original = original.replace(r"\n", " ").replace(r"\t", " ").replace(r"\r", " ")
        tokens, index = {}, 1
        for name in sorted({n for n in self.names if n and n not in self.protected}):
            while re.search(rf"(?:아이|다른 자녀)\s*{index}", original):  # 띄어 쓴 번호도 원문과 구별해요.
                index += 1
            tokens[name] = f"⟪보호자의 다른 자녀{index}⟫" if name in self.family else f"⟪아이{index}⟫"
            index += 1

        def mask(value, anywhere=True):
            return mask_child_names(value, tokens, replacement=lambda m: tokens[m[0]], protected=self.protected, anywhere=anywhere)

        def markers(value):
            return Counter({mark: value.count(mark) for mark in ("⟪", "⟫", "○○")}) + Counter(
                re.sub(r"\s+", "", number) for number in re.findall(r"(?:아이|보호자의 다른 자녀)\s*\d+", value))

        remaining = markers(original)
        names = {token[1:-1]: name for name, token in tokens.items()}

        def restore(value):
            value = re.sub(r"⟪?((?:아이|보호자의 다른 자녀)\d+)⟫?", lambda match: names.get(match[1], match[0]), value)
            # 각 반환 글에서 입력에 있던 표시 개수만 허용한다. 본문·인용은 각각 같은 원문을 쓸 수 있다.
            counts = markers(value)
            if counts - remaining:
                raise ModelError("이름 자리표를 복원하지 못했어요", error_type="name_restore")
            return value

        # 지시문은 우리가 쓴 글이라 이름이 따로 떨어져 있어요. 넓게 가리면 '무엇이든'의 '이든'까지 바뀌어 지시가 깨져요
        masked_system, masked_data = mask(system, anywhere=False), _text(data, mask)
        if masked_system == system and masked_data == data:
            return self.model.json(system, user)
        check = reply_check.set(lambda result: _text(result, restore))
        try:
            # 이름과 글자가 같은 보통 낱말도 가려져요. 글을 쓰는 AI는 무엇을 가렸는지 듣지 못하면 모두 아이로 읽어요
            told = f"{masked_system}\n\n{PROMPT.read_text(encoding='utf-8')}" if self.note else masked_system
            result = self.model.json(told, json.dumps(masked_data, ensure_ascii=False))
        finally:
            reply_check.reset(check)
        return _text(result, restore)
