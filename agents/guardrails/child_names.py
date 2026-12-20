"""이름별 자리표는 모델 호출 안에서만 쓰고 반환값을 검사 전에 복원한다."""

import json
import re
from collections import Counter

from agents.guardrails.sensitive import is_reference_key
from agents.llm import ModelError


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

    def __init__(self, model, names, *, protected=()):
        self.model, self.names, self.protected = model, names, protected

    def json(self, system, user):
        from app.core.memory_rules import mask_child_names

        if not any(n and n not in self.protected for n in self.names):
            return self.model.json(system, user)
        data = json.loads(user)
        original = system + json.dumps(data, ensure_ascii=False)
        tokens, index = {}, 1
        for name in sorted({n for n in self.names if n and n not in self.protected}):
            while f"아이{index}" in original:  # 괄호가 지워진 자리표도 입력과 구별되게
                index += 1
            tokens[name] = f"⟪아이{index}⟫"
            index += 1

        def mask(value):
            return mask_child_names(value, tokens, replacement=lambda m: tokens[m[0]], protected=self.protected)

        def markers(value):
            return Counter({mark: value.count(mark) for mark in ("⟪", "⟫", "○○")}) + Counter(re.findall(r"아이\d+", value))

        remaining = markers(original)
        by_token = {token: name for name, token in tokens.items()}
        # 긴 조사를 먼저 읽어 이랑을 이로 잘라 복원하지 않는다.
        pattern = re.compile("(" + "|".join(re.escape(token) for token in by_token) + r")((?:으로|이랑|은|는|이|가|을|를|과|와|로|랑|아|야)?)")

        def replacement(match):
            name, particle = by_token[match[1]], match[2]
            final = (ord(name[-1]) - 0xAC00) % 28 if "가" <= name[-1] <= "힣" else None
            if particle and final is not None:
                for consonant, vowel in (("은", "는"), ("이", "가"), ("을", "를"), ("과", "와"),
                                         ("으로", "로"), ("이랑", "랑"), ("아", "야")):
                    if particle in (consonant, vowel):
                        particle = consonant if final and not (consonant == "으로" and final == 8) else vowel
                        break
            return name + particle

        def restore(value):
            value = pattern.sub(replacement, value)
            # 각 반환 글에서 입력에 있던 표시 개수만 허용한다. 본문·인용은 각각 같은 원문을 쓸 수 있다.
            counts = markers(value)
            if counts - remaining:
                raise ModelError("이름 자리표를 복원하지 못했어요")
            return value

        masked_system, masked_data = mask(system), _text(data, mask)
        if masked_system == system and masked_data == data:
            return self.model.json(system, user)
        result = self.model.json(masked_system, json.dumps(masked_data, ensure_ascii=False))
        return _text(result, restore)
