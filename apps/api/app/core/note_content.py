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
    """교사가 확인한 준비물 원문은 직접 편집한 본문을 우선해 복원해요."""
    if any(line["key"] == "supplies" and line["value"].strip() for line in content["items"]):
        return content
    sentences = [check["sentence"] for check in checks if check["id"] in resolved
                 and check["item_key"] == "supplies" and check["kind"] == "date_check"
                 and (check.get("sentence") or "").strip()]
    pending = any(c["item_key"] == "supplies" and c["id"] not in resolved for c in checks)
    if not sentences and supplies.strip() not in NO_SUPPLIES and not pending:
        sentences = [supplies]
    if not sentences:
        return content
    return {**content, "items": [*[line for line in content["items"] if line["key"] != "supplies"], dict(
        key="supplies", label="준비물", value="\n".join(sentences), source=dict(type="teacher_input"))]}
