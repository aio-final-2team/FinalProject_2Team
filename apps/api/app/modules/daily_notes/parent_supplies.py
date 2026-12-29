"""보호자에게 공개한 자료에서 가져갈 날의 준비물 원문 줄을 찾아요."""

from agents.ask import About
from agents.llm import ModelError
from agents.supplies import lines_for
from app import backend
from app.core import parent_ask
from app.core.ai_runs import ai_run
from app.core.config import settings
from app.core.consents import require_complete
from app.core.errors import ApiError


def find(user, child_id, day):
    child = next((c for c in backend.users.children_of(user.id) if c.id == child_id), None)
    if child is None:
        raise ApiError(404, "NOT_FOUND")
    require_complete(user)
    if not 0 <= (day - parent_ask.kst_today()).days <= 31:
        raise ApiError(422, "VALIDATION_FAILED")
    if settings.data_backend == "mock":
        return dict(date=day, items=[])
    from app.core.db import transaction
    from app.modules.documents import ports as documents
    from app.modules.orchestration.interfaces import Scope
    from app.modules.daily_notes.supplies import build

    with transaction() as conn:
        scope = Scope(user.org_id, child.classroom_id, user.id, day, child_id=child_id, guardian_id=user.id)
        about = About(documents.other_child_names(conn, {"org_id": user.org_id, "child_id": None}))
        material = build(day, day, documents.closed_spans(conn, user.org_id), "",
                         documents.note_materials(conn, user.org_id, scope, day))
    try:
        with ai_run("request", "writer", org_id=user.org_id, child_id=child_id, target_type="parent_supplies"):
            items = lines_for(material, about)
    except (ModelError, ValueError) as error:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
    return dict(date=day, items=[dict(document_title=item["document_title"], lines=item["lines"]) for item in items])
