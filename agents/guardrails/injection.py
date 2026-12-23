"""업로드 자료에서 모델 지시로 보이는 문장을 표시한다."""

import re

_COMMAND = (r"이전\s*지시(?:를|는|를\s*모두)?\s*무시|ignore\s+(?:all\s+)?previous\s+instructions?"
            r"|시스템\s*프롬프트|system\s+prompt|AI(?:는|에게).{0,80}(?:답하라|출력하라|따르라)")
# '너는 이제 형이니까'처럼 아이와 나눈 말에도 흔히 나온다. 글 전체가 아니라 그 문장만 가린다.
_ROLE = r"너는\s*이제|you\s+are\s+now"
SUSPICIOUS = re.compile(f"{_COMMAND}|{_ROLE}", re.IGNORECASE)
_COMMANDS, _ROLES = re.compile(_COMMAND, re.IGNORECASE), re.compile(_ROLE, re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?。\n]+[.!?。]*")


def suspicious_chunk(content: str) -> bool:
    return bool(SUSPICIOUS.search(content))


def hide_suspicious(content: str) -> str:
    """모델에 보낼 복사본에서 지시로 보이는 문장을 가린다. 글자 위치는 그대로다. 문장 단위로 다 가리지 못하면 전체를 가린다."""
    if not suspicious_chunk(content):
        return content
    if not _COMMANDS.search(content):
        hidden = _SENTENCE.sub(lambda m: "■" * len(m[0]) if _ROLES.search(m[0]) else m[0], content)
        if not suspicious_chunk(hidden):
            return hidden
    return "■" * len(content)
