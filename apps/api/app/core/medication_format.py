"""투약 글의 뜻을 추측하지 않고 빈 칸·숫자·시계 범위만 확인해요."""
import re
from app.core.constants import MEDICATION_FIELDS


def medication_problem(fields, *, required=False):
    if required:
        for key in MEDICATION_FIELDS:
            if not (fields.get(key) or '').strip():
                return key, '약 이름·양·먹일 때를 보호자께 확인해 주세요.'
    dose = re.fullmatch(r'([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[a-zA-Z가-힣㎖]*', (fields.get('medication_dose') or '').strip())
    if dose and float(dose[1]) <= 0:
        return 'medication_dose', '먹일 양이 0 이하예요. 약 봉투의 양을 다시 확인해 주세요.'
    clock = re.fullmatch(r'(오전|오후)?\s*(\d+)(?::(\d+)(?::(\d+))?|시(?:\s*(\d+)분|\s*(반))?)',
                         (fields.get('medication_time') or '').strip())
    if clock:
        period, hour, minute, second, ko_minute, half = clock.groups()
        if not (1 <= int(hour) <= 12 if period else 0 <= int(hour) <= 23) or int(minute or ko_minute or 0) > 59 or int(second or 0) > 59:
            return 'medication_time', '먹일 시각이 맞지 않아요. 몇 시인지 다시 확인해 주세요.'
    return None
