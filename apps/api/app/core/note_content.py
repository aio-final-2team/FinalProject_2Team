"""저장·확인·발송 모두 같은 알림장 본문 검사를 거쳐요."""
from pydantic import ValidationError

from agents.graphs.daily_note import NO_SUPPLIES

from app.api.schemas.actions import NoteContent
from app.core.errors import ApiError


def validate_content(content):
    try:
        NoteContent.model_validate(content)
    except ValidationError:
        raise ApiError(422, "VALIDATION_FAILED", field="content") from None


def restore_supplies(content, checks, resolved, supplies=""):
    """선생님이 적은 준비물은 줄이 빠져도 원문 그대로 돌아와요. 직접 고친 줄이 있거나 볼 확인이 남았으면 그대로 둬요."""
    if (supplies.strip() in NO_SUPPLIES
            or any(line["key"] == "supplies" and line["value"].strip() for line in content["items"])
            or any(c["item_key"] == "supplies" and c["id"] not in resolved for c in checks)):
        return content
    return {**content, "items": [*[line for line in content["items"] if line["key"] != "supplies"], dict(
        key="supplies", label="준비물", value=supplies, source=dict(type="teacher_input"))]}


def supplies_changed(before, after):
    """출처·제목·다른 항목의 정정은 챙긴 준비물을 바꾸지 않아요."""
    def values(content):
        return [line["value"].strip() for line in content.get("items", []) if line["key"] == "supplies"]
    return values(before) != values(after)


def resolved_for_patch(before, content, checks, resolved, supplies="", *, edited=True):
    """준비물을 직접 고치거나 비우면 옛 준비물 확인은 바로 내려요. 다른 항목 확인과 고른 해결은 그대로 둬요."""
    ids = set(resolved)
    if (edited and supplies_changed(before, content)
            and (any(line["key"] == "supplies" and line["value"].strip() for line in content["items"])
                 or supplies.strip() in NO_SUPPLIES)):
        ids |= {c["id"] for c in checks if c["item_key"] == "supplies"}
    return ids


def corrected_meals(before, after):
    """바꾼 식단은 그 아이의 본문에서만 옛 사진·출처와 분리해요."""
    old = [line for line in before["items"] if line["key"] == "meal"]
    changed = [line["value"].strip() for line in old] != [
        line["value"].strip() for line in after["items"] if line["key"] == "meal"]
    hidden = changed or any(line.get("meal_photo_hidden") for line in old)
    return {**after, "items": [
        {**line, "meal_photo_hidden": True, "source": {"type": "teacher_input"}}
        if line["key"] == "meal" and hidden else line for line in after["items"]]}
