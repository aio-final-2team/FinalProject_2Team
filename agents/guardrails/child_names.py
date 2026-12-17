"""이름별 자리표는 모델 호출 안에서만 쓰고 반환값을 검사 전에 복원한다."""

import json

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

        data = json.loads(user)
        original = system + json.dumps(data, ensure_ascii=False)
        literals = {"⟪" + part.split("⟫", 1)[0] + "⟫" for part in original.split("⟪")[1:] if "⟫" in part}
        tokens, index = {}, 1
        for name in sorted({n for n in self.names if n and n not in self.protected}):
            while f"아이{index}" in original:  # 괄호가 지워진 자리표도 입력과 구별되게
                index += 1
            tokens[name] = f"⟪아이{index}⟫"
            index += 1

        def mask(value):
            return mask_child_names(value, tokens, replacement=lambda m: tokens[m[0]], protected=self.protected)

        def restore(value):
            for name, token in tokens.items():
                value = value.replace(token, name)
            # 입력에 있던 표시만 허용하고 새로 남은 손상은 기존 모델 오류 인계로 보낸다.
            unchecked = value
            for literal in literals:
                unchecked = unchecked.replace(literal, "")
            bare = [token[1:-1] for token in tokens.values()]
            if any(marker in unchecked for marker in ("⟪", "⟫", "○○", *bare)):
                raise ModelError("이름 자리표를 복원하지 못했어요")
            return value

        result = self.model.json(mask(system), json.dumps(_text(data, mask), ensure_ascii=False))
        return _text(result, restore)
