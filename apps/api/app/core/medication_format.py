"""투약 글의 뜻을 추측하지 않고 숫자와 시계 범위만 확인해요. 빈 칸은 담임이 보호자 글을 보고 정해요."""
import re


def medication_problem(fields):
    dose = re.fullmatch(r'([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[a-zA-Z가-힣㎖]*', (fields.get('medication_dose') or '').strip())
    value = fields.get('medication_dose') or ''
    # 부호 앞에 숫자가 없고, 앞 글자에 바로 붙은 이음표나 '말 - 숫자' 구분자가 아닐 때만 음수로 봐요.
    negative = any((not value[:m.start()] or not value[m.start() - 1].isalnum())
                   and not re.search(r'\d', value[:m.start()])
                   and not (value[:m.start()].strip() and m[0][1:2].isspace())
                   for m in re.finditer(r'[-−]\s*(?:\d+(?:\.\d+)?|\.\d+)', value))
    if negative or dose and float(dose[1]) <= 0:
        return 'medication_dose', '먹일 양이 0 이하예요. 약 봉투의 양을 다시 확인해 주세요.'
    clock = re.fullmatch(r'(오전|오후)?\s*(\d+)(?::(\d+)(?::(\d+))?|시(?:\s*(\d+)분|\s*(반))?)',
                         (fields.get('medication_time') or '').strip())
    if clock:
        period, hour, minute, second, ko_minute, half = clock.groups()
        if not (1 <= int(hour) <= 12 if period else 0 <= int(hour) <= 23) or int(minute or ko_minute or 0) > 59 or int(second or 0) > 59:
            return 'medication_time', '먹일 시각이 맞지 않아요. 몇 시인지 다시 확인해 주세요.'
    return None
