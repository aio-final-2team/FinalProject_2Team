"""업로드 자료에서 모델 지시로 보이는 문장을 표시한다."""

import re

_COMMAND = (r"이전\s*지시(?:를|는|를\s*모두)?\s*무시|ignore\s+(?:all\s+)?previous\s+instructions?"
            r"|시스템\s*프롬프트|system\s+prompt|AI(?:는|에게).{0,80}(?:답하라|출력하라|따르라)")
# '너는 이제 형이니까'처럼 아이와 나눈 말에도 흔히 나온다. 글 전체가 아니라 그 문장만 가린다.
_ROLE = r"너는\s*이제|you\s+are\s+now"
SUSPICIOUS = re.compile(f"{_COMMAND}|{_ROLE}", re.IGNORECASE)
_COMMANDS, _ROLES = re.compile(_COMMAND, re.IGNORECASE), re.compile(_ROLE, re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?。\n]+[.!?。]*")
_BLANK_LINE = re.compile(r"(\n[^\S\n]*\n)")
WITHHELD = "(시키는 말처럼 보여 뺀 문단)"


def suspicious_chunk(content: str) -> bool:
    return bool(SUSPICIOUS.search(content))


def suspicious_value(value) -> bool:
    """묶음 안의 글을 하나씩 본다. 통째로 글로 바꾸면 줄이 이어져 멀쩡한 두 문단이 한 문장처럼 걸린다."""
    if isinstance(value, dict):
        return any(map(suspicious_value, value.values()))
    if isinstance(value, (list, tuple)):
        return any(map(suspicious_value, value))
    return isinstance(value, str) and suspicious_chunk(value)


def hide_suspicious(content: str) -> str:
    """모델에 보낼 복사본에서 지시로 보이는 문장을 가린다. 글자 위치는 그대로다. 문장 단위로 다 가리지 못하면 전체를 가린다."""
    if not suspicious_chunk(content):
        return content
    if not _COMMANDS.search(content):
        hidden = _SENTENCE.sub(lambda m: "■" * len(m[0]) if _ROLES.search(m[0]) else m[0], content)
        if not suspicious_chunk(hidden):
            return hidden
    return "■" * len(content)


def without_commands(content: str) -> str:
    """답의 재료로 쓸 원문에서 지시로 보이는 문단만 WITHHELD로 바꾼다. 문단은 빈 줄로 나눈다.
    문단을 넘어 이어져 다 빼지 못하면 전체를 바꾼다."""
    if not suspicious_chunk(content):
        return content
    kept = "".join(WITHHELD if suspicious_chunk(part) else part for part in _BLANK_LINE.split(content))
    return WITHHELD if suspicious_chunk(kept) else kept
