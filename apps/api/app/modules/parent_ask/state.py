"""현재 카드의 약 목록·최초 원문을 정의하는 한 자리예요. AI/DB는 없어요."""

from copy import deepcopy

from app.core.constants import MEDICATION_FIELDS


def _fields(value):
    return {field: str(item).strip() for field in MEDICATION_FIELDS
            if (item := (value or {}).get(field)) is not None and str(item).strip()}


def medications(send, choice=None):
    """약은 하나여도 목록이에요. care 입력은 한 약에 대한 호환 입력으로만 적용해요."""
    choice = choice or {}
    meds = deepcopy(send.get("meds") or [send.get("care") or {}])
    if "medications" in choice:
        meds = deepcopy(choice["medications"] or [{}])
    if len(meds) == 1:
        meds[0].update({field: value for field, value in (choice.get("care") or {}).items() if field in MEDICATION_FIELDS})
    return [_fields(med) for med in meds]


def write_medications(send, meds, choice=None):
    """같은 목록에서 표시 care와 기존 선택 스냅샷을 함께 갱신해 옛 값이 살아나지 않게 해요."""
    meds = [_fields(med) for med in meds] or [{}]
    send["meds"] = deepcopy(meds)
    send["care"] = deepcopy(meds[0]) if len(meds) == 1 else {}
    if choice is not None:
        selected = {field for field in (choice.get("care") or {}) if field in MEDICATION_FIELDS}
        other = {field: value for field, value in (choice.get("care") or {}).items() if field not in MEDICATION_FIELDS}
        if "medications" in choice or selected and len(meds) > 1:
            choice["medications"] = deepcopy(meds)
        elif selected:
            other.update({field: meds[0].get(field) for field in selected})
        if other:
            choice["care"] = other
        else:
            choice.pop("care", None)


def freeze(reading):
    """카드별 body/source를 최초 원문으로 확정해 다음 글의 기본값을 쓰지 않게 해요."""
    frozen = deepcopy(reading)
    for send in frozen.get("sends") or []:
        send.setdefault("body", frozen.get("text", ""))
        send.setdefault("source_text", send["body"])
        if send["type"] == "medication":
            write_medications(send, medications(send))
    return frozen
