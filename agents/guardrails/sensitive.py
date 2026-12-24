"""모델 입력 가리기와 답변 초안 검사가 공유하는 민감정보 형식."""

import logging
import re
from collections import Counter

SENSITIVE = re.compile(
    r"(?P<phone>(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d))"
    r"|(?P<resident>(?<!\d)\d{6}[- ]?[1-4]\d{6}(?!\d))"
    r"|(?P<account>(?<!\d)\d{3,6}[- ]\d{2,6}[- ]\d{3,6}(?!\d))"
    r"|(?P<email>[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"
)

# 전화번호 모양(휴대폰·지역번호·인터넷 전화). 지역번호로 시작하는 번호는 위에서 계좌번호로 잡힌다.
PHONE = re.compile(r"0\d{1,3}[- .]?\d{3,4}[- .]?\d{4}")

# 참조 ID(UUID)는 숫자만 든 토막이 계좌번호 모양이어도 가리지 않는다. 앞뒤가 16진수·하이픈이면 UUID가 아니다.
UUID = re.compile(r"((?<![0-9A-Fa-f-])[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}(?![0-9A-Fa-f-]))")

LABELS = {"phone": "전화번호", "resident": "주민등록번호", "account": "계좌번호", "email": "이메일"}
REFERENCE_IDS = {"id", "request_id", "note_id", "record_id", "chunk_id", "document_id", "child_id"}


def mask_sensitive(text: str, *, phones=False) -> str:
    """phones면 전화번호는 원문 그대로 둔다. 원이 안내한 공식 자료에만 쓴다."""
    pieces = UUID.split(text)
    counts = Counter()

    def mask(match):
        if phones and PHONE.fullmatch(match[0]):
            return match[0]
        counts[match.lastgroup] += 1
        return f"[{LABELS[match.lastgroup]}]"

    result = "".join(piece if index % 2 else SENSITIVE.sub(mask, piece) for index, piece in enumerate(pieces))
    if counts or len(pieces) > 1:
        damage = Counter(pieces[1::2]) - Counter(UUID.findall(result))
        logging.getLogger(__name__).info("replaced_count=%s reference_damage_count=%d", dict(counts), damage.total())
    return result


def is_reference_key(key) -> bool:
    """참조 ID 칸(`id`, `*_id`)과 ID 목록 칸(`ids`, `*_ids`)은 UUID가 계좌번호 모양에 걸리지 않게 그대로 둔다.
    목록에 없는 새 ID 칸도 같다."""
    return isinstance(key, str) and (key in REFERENCE_IDS or key in {"id", "ids"}
                                     or key.endswith("_id") or key.endswith("_ids"))


def mask_nested(value, *, phones=False):
    """모델에 보낼 중첩 자료의 글을 가린다. 참조 ID는 인용 대조에 필요하므로 유지한다."""
    if isinstance(value, str):
        return mask_sensitive(value, phones=phones)
    if isinstance(value, list):
        return [mask_nested(item, phones=phones) for item in value]
    if isinstance(value, dict):
        return {key: item if is_reference_key(key) else mask_nested(item, phones=phones)
                for key, item in value.items()}
    return value
