"""준비물을 고친 저장은 먼저 끝내고, 같은 판의 준비물 확인만 다시 읽어요."""
import json
from contextlib import contextmanager
from copy import deepcopy
from sqlalchemy import text
from app.core.config import settings
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.note_content import supplies_changed
from app.core.schedule import next_school_day
from app.modules.daily_notes import supplies, review
PREFIX = "supplies-pending-"
def pending(checks):
    return any(c["id"].startswith(PREFIX) for c in checks)
def edited(before, content, checks, resolved):
    if not supplies_changed(before, content):
        if any(c["id"] in resolved and c["id"].startswith(PREFIX) for c in checks):
            raise ApiError(409, "INVALID_TRANSITION", "준비물을 다시 확인 중이에요. 잠시 뒤 확인해 주세요.")
        return checks
    check = supplies._check("check_failed", "고친 준비물을 다시 확인 중이에요.", "잠시 뒤 확인해 주세요.")
    return [c for c in checks if c["item_key"] != "supplies"] + [dict(check, id=PREFIX + check["id"])]
@contextmanager
def current(user, note_id):
    if settings.data_backend == "mock":
        from app.mock import notes, store, calendar
        with store._lock:
            note = store.state().notes[note_id]
            notes.input_in_scope(user, note.input_id)
            words = "\n".join(i["value"] for i in note.content["items"] if i["key"] == "supplies")
            closed = calendar.closed_spans(user.org_id)
            material = supplies.build(note.note_date, next_school_day(note.note_date, closed), closed, words, [])
            yield deepcopy(vars(note)), material, {}, note
    else:
        from app.core import scope
        with transaction() as conn:
            scoped = scope.note_in_scope(user, note_id, connection=conn)
            entry = conn.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id FOR UPDATE"), {"id": scoped["input_id"]}).mappings().one()
            note = dict(conn.execute(text("SELECT * FROM daily_notes WHERE id=:id FOR UPDATE"), {"id": note_id}).mappings().one())
            target = review.user_scope(conn, user, entry["classroom_id"])
            words = "\n".join(i["value"] for i in note["content"]["items"] if i["key"] == "supplies")
            names = list(conn.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), {"org": user.org_id}))
            material = supplies.material(conn, target, note["note_date"], words, lock=True)
            yield note, material, {"mask_names": names}, conn
def refresh(user, note_id, version):
    with current(user, note_id) as (note, before, payload, _):
        if note["version"] != version or not pending(note["open_checks"]):
            return
    decided = supplies.decide(before, payload, live=settings.data_backend != "mock" and settings.daily_note_writer == "graph", strict=True)
    if before and (settings.data_backend == "mock" or settings.daily_note_writer != "graph"):
        decided = dict(decided, checks=[supplies._check("check_failed", "고친 준비물을 AI가 확인하지 못했어요.", "준비물과 원 일정을 직접 확인해 주세요.")])
    with current(user, note_id) as (now, material, _, sink):
        if now["version"] != version or now["status"] in ("ready", "sent") or not pending(now["open_checks"]):
            return
        checked = supplies.settle(decided, before, material)
        checks = [c for c in now["open_checks"] if c["item_key"] != "supplies"] + checked["checks"]
        status = "needs_check" if checks else "draft"
        if settings.data_backend == "mock":
            sink.open_checks, sink.status, sink.version = checks, status, version + 1
        else:
            sink.execute(text("UPDATE daily_notes SET open_checks=CAST(:checks AS jsonb),status=:status,version=version+1 WHERE id=:id"),
                         {"id": note_id, "checks": json.dumps(checks), "status": status})
            if not sink.scalar(text("SELECT EXISTS(SELECT 1 FROM daily_notes n,jsonb_array_elements(n.open_checks) c WHERE n.input_id=:id AND c->>'item_key'='supplies')"), {"id": now["input_id"]}):
                review.release_supplies(sink, user, now["input_id"])
