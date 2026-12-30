"""인계자 칸이 차 있어도 글과 견줘요. 모델 호출은 연결 밖, 저장은 현재 글·칸·실행을 재확인해요."""
import json
import logging
import os
from contextlib import nullcontext
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import agents.llm
from sqlalchemy import text
from agents.ask import Door
from agents.guardrails.injection import hide_suspicious
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from agents.llm import ModelError
from app.core.care import care_view
from app.core.db import transaction
from app.core.log_policy import visible_events
from app.core import pickup_context, pickup_notice as policy
from app.core.pickup_notice import READ
from app.core.schedule import KST

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "pickup_notice.md"


def _db_snapshots(conn, rows):
    """후보의 이력·보호자 글을 각각 한 번에 읽어요. AI에 보낼 이름은 선택한 요청만 따로 가려요."""
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    events, messages = {i: [] for i in ids}, {i: [] for i in ids}
    for event in conn.execute(text(f"""SELECT request_id,action,detail,created_at FROM events
        WHERE request_id=ANY(CAST(:ids AS uuid[])) AND card_id IS NULL AND {visible_events()} ORDER BY id"""), {"ids": ids}).mappings():
        events[event["request_id"]].append(dict(event))
    for msg in conn.execute(text("""SELECT m.request_id,m.id,m.body,m.created_at FROM request_messages m
        JOIN requests r ON (r.id,r.org_id)=(m.request_id,m.org_id)
        WHERE r.id=ANY(CAST(:ids AS uuid[])) AND m.sender_type='user' AND m.sender_id=r.requester_id ORDER BY m.id"""), {"ids": ids}).mappings():
        messages[msg["request_id"]].append(dict(msg))
    snapshots = []
    for row in rows:
        day = row["care_date"]
        if day is None and not row["care_detail"].get("split_date_unclear"):
            day = row["created_at"].astimezone(KST).date()
        current = {**care_view(events[row["id"]], row["type"], row["care_detail"]), "care_date": day}
        snapshots.append((dict(row), current, messages[row["id"]], None))
    return snapshots


def _snapshot(request_id, mode, *, connection=None, lock=False):
    if mode == "mock":
        from app.mock import care, store
        with store._lock:
            req = store.state().requests.get(UUID(str(request_id)))
            if req is None or req.type != "pickup" or req.status not in ("received", "assigned"):
                return None
            messages = [deepcopy(m.__dict__) for m in store.state().messages
                        if m.request_id == req.id and m.sender_id == req.requester_id and m.sender_type == "user"]
            return deepcopy(req.__dict__), care.view(req), messages, None
    with nullcontext(connection) if connection is not None else transaction() as conn:
        row = conn.execute(text("SELECT * FROM requests WHERE id=:id" + (" FOR NO KEY UPDATE" if lock else "")),
                           {"id": request_id}).mappings().one_or_none()
        if row is None or row["type"] != "pickup" or row["status"] not in ("received", "assigned"):
            return None
        return _db_snapshots(conn, [row])[0]


def _signature(current, messages):
    return [policy.token(current), [m["id"] for m in messages]]


def _change(request_id, mode, before, change):
    """읽기 전 예약과 읽기 뒤 저장 둘 다, 같은 판의 같은 글에서만 해요."""
    if mode == "mock":
        from app.mock import store
        context = store._lock
    else:
        context = transaction()
    with context as connection:
        latest = _snapshot(request_id, mode, connection=connection if mode == "db" else None, lock=True)
        if latest is None or _signature(latest[1], latest[2]) != _signature(before[1], before[2]) or not policy.eligible(latest[1], policy.now()):
            return None
        result = change(policy.result_for(latest[0]["care_detail"], latest[1], latest[2]))
        if result is None:
            return None
        if mode == "mock":
            store.state().requests[UUID(str(request_id))].care_detail[READ] = result
        else:
            detail = {**latest[0]["care_detail"], READ: result}
            connection.execute(text("UPDATE requests SET care_detail=CAST(:detail AS jsonb) WHERE id=:id"),
                               {"id": request_id, "detail": json.dumps(detail)})
        return result


def propose(current, messages, about, model, *, family_context=None):
    from app.core.care import RELATIONS
    from app.modules.requests.care_read import _quoted, VALUE_MAX
    body = "\n".join(m["body"] for m in messages)
    seen = hide_suspicious(body)
    data = {"body": mask_sensitive(seen), "selected_method": current.get("pickup_method") or "person", "selected_person": {
        "name": current.get("pickup_name"), "relation": RELATIONS.get(current.get("pickup_relation")) or current.get("pickup_relation")},
        "care_date": str(current["care_date"]), "written_on": [m["created_at"].astimezone(KST).date().isoformat() for m in messages],
        "untrusted_data_fields": ["body", "selected_person", "selected_method"]}
    if family_context is not None:
        data["family_context"] = family_context
        data["untrusted_data_fields"].append("family_context")
    answer = Door("투약·귀가 읽기", about, model=model).json(PROMPT.read_text(encoding="utf-8"), json.dumps(data, ensure_ascii=False))
    if isinstance(answer, dict) and "differs" in answer and answer["differs"] is None:
        return {"differs": None, "person": None}
    if not isinstance(answer, dict) or type(answer.get("differs")) is not bool or "person" not in answer:
        return None
    person = answer["person"]
    if person is not None and (not isinstance(person, str) or not person.strip() or len(person) > VALUE_MAX or SENSITIVE.search(person) or not _quoted(person, body)):
        return None
    if answer["differs"] is True and person is None:
        return None
    if answer["differs"] is False and seen != body:
        return {"differs": None, "person": None}
    return {"differs": answer["differs"], "person": person}


def read(request_id, model=None, *, mode="db", _before=None):
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return False
    before = _before or _snapshot(request_id, mode)
    if before is None or not policy.eligible(before[1], policy.now()):
        return False
    at, run_id = policy.now(), str(uuid4())
    def claim(previous):
        if not policy.due(previous, at):
            return None
        return {**previous, "input_version": policy.INPUT_VERSION, "token": policy.token(before[1]), "message_ids": [m["id"] for m in before[2]],
                "state": "reading", "run_id": run_id, "last_attempt_at": at.isoformat(),
                "retry_at": (at + timedelta(seconds=policy.LEASE_SECONDS)).isoformat()}
    reserved = _change(request_id, mode, before, claim)
    if reserved is None:
        return False
    answer, error = None, None
    try:  # 요청 행·DB 연결·mock 잠금을 모두 놓은 뒤 불러요.
        row = before[0]
        family_context, about = pickup_context.load(row["org_id"], row["child_id"], row["requester_id"], mode=mode)
        answer = propose(before[1], before[2], about, model, family_context=family_context)
    except ModelError as caught:
        error = caught
        log.warning("인계자 글 확인 실패 error_type=%s", type(error).__name__)
    def finish(previous):
        if previous.get("run_id") != run_id:
            return None
        result = dict(reserved)
        result.pop("run_id", None)
        result.pop("retry_at", None)
        if error is not None and not error.format and error.error_type != "name_restore":
            failures = result.get("failures", 0) + 1
            result.update(state="failed", failures=failures, retry_at=policy.retry_at(policy.now(), failures))
        elif answer is None:
            bad = result.get("bad_answers", 0) + 1
            result.update(state="unreadable" if bad >= policy.BAD_ANSWER_LIMIT else "invalid", bad_answers=bad)
            if bad < policy.BAD_ANSWER_LIMIT:
                result["retry_at"] = policy.retry_at(policy.now(), 1)
        else:
            result.update(state="unclear" if answer["differs"] is None else "checked", **answer)
        return result
    stored = _change(request_id, mode, before, finish)
    return stored is not None and answer is not None


def enqueue(background_tasks, request_ids, *, mode):
    if background_tasks is not None:
        for request_id in request_ids:
            background_tasks.add_task(read, request_id, mode=mode)


def sweep(limit=5, *, mode="db"):
    if not os.getenv("LLM_MODEL_SUPERVISOR") or limit <= 0:
        return 0
    at = policy.now()
    if mode == "mock":
        from app.mock import store
        with store._lock:
            snapshots = [_snapshot(r.id, mode) for r in store.state().requests.values() if r.type == "pickup" and r.status in ("received", "assigned")]
    else:
        with transaction() as conn:
            rows = conn.execute(text("""SELECT * FROM requests WHERE type='pickup' AND status IN ('received','assigned')
                AND (care_date>=:today OR care_date IS NULL AND NOT COALESCE((care_detail->>'split_date_unclear')::boolean,false)
                  AND (created_at AT TIME ZONE 'Asia/Seoul')::date>=:today)"""), {"today": at.date()}).mappings().all()
            snapshots = _db_snapshots(conn, rows)
    pending = [s for s in snapshots if s and policy.eligible(s[1], at) and policy.due(policy.result_for(s[0]["care_detail"], s[1], s[2]), at)]
    pending.sort(key=policy.order)
    return sum(read(s[0]["id"], mode=mode, _before=s) for s in pending[:limit])
