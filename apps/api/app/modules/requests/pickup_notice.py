"""등록 인계자 칸이 차 있어도 보호자 글과 견줘요. 뜻은 AI, 코드는 원문 인용·현재 판만 검사해요."""
import json
import logging
import os
from copy import deepcopy
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
import agents.llm
from agents.ask import About, Door
from agents.guardrails.injection import hide_suspicious
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from agents.llm import ModelError
from app.core.db import transaction
from app.core.pickup_notice import IDENTITY, READ, token
from app.core.schedule import KST

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "pickup_notice.md"


def _snapshot(request_id, mode, *, with_about=False):
    if mode == "mock":
        from app.mock import care, store
        with store._lock:
            req = store.state().requests.get(UUID(str(request_id)))
            if req is None or req.type != "pickup" or req.status not in ("received", "assigned"):
                return None
            current = care.view(req)
            row = deepcopy(req.__dict__)
            messages = [deepcopy(m.__dict__) for m in store.state().messages if m.request_id == req.id and m.sender_id == req.requester_id and m.sender_type == "user"]
            names = tuple(c.display_name for c in store.state().children.values() if c.org_id == req.org_id and c.id != req.child_id)
            about = About(names, (store.state().children[req.child_id].display_name,))
    else:
        from app.modules.requests import care
        from app.modules.requests.supervisor import about as request_about
        with transaction() as conn:
            row = conn.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": request_id}).mappings().one_or_none()
            if row is None or row["type"] != "pickup" or row["status"] not in ("received", "assigned"):
                return None
            row = dict(row)
            current = care.view(conn, row)
            messages = [dict(m) for m in conn.execute(text("""
                SELECT id,body,created_at FROM request_messages WHERE request_id=:id AND org_id=:org
                AND sender_type='user' AND sender_id=:parent ORDER BY id
            """), {"id": request_id, "org": row["org_id"], "parent": row["requester_id"]}).mappings()]
        about = request_about(row) if with_about else None
    if not any(current.get(k) for k in IDENTITY):
        return None
    return row, current, messages, about


def _signature(current, messages):
    return [token(current), [m["id"] for m in messages]]


def propose(current, messages, about, model):
    from app.core.care import RELATIONS
    from app.modules.requests.care_read import _quoted, VALUE_MAX
    body = "\n".join(m["body"] for m in messages)
    seen = hide_suspicious(body)
    data = {"body": mask_sensitive(seen), "selected_person": {
        "name": current.get("pickup_name"), "relation": RELATIONS.get(current.get("pickup_relation")) or current.get("pickup_relation")},
        "care_date": str(current["care_date"]) if current["care_date"] else None, "written_on": [m["created_at"].astimezone(KST).date().isoformat() for m in messages],
        "untrusted_data_fields": ["body", "selected_person"]}
    answer = Door("투약·귀가 읽기", about, model=model).json(PROMPT.read_text(encoding="utf-8"), json.dumps(data, ensure_ascii=False))
    if not isinstance(answer, dict) or type(answer.get("differs")) is not bool or "person" not in answer:
        return None
    person = answer["person"]
    if person is not None and (not isinstance(person, str) or not person.strip() or len(person) > VALUE_MAX or SENSITIVE.search(person) or not _quoted(person, body)):
        return None
    if answer["differs"] and person is None or not answer["differs"] and seen != body:
        return None
    return {"differs": answer["differs"], "person": person}


def read(request_id, model=None, *, mode="db"):
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return False
    before = _snapshot(request_id, mode, with_about=True)
    if before is None:
        return False
    row, current, messages, about = before
    if (row["care_detail"].get(READ) or {}).get("token") == token(current):
        return False
    try:  # 요청 행·mock 잠금을 쥔 채 AI를 기다리지 않아요
        answer = propose(current, messages, about, model)
    except ModelError as error:
        log.warning("인계자 글 확인 실패 error_type=%s", type(error).__name__)
        return False  # 성공 표시를 남기지 않아 주기 점검이 다시 읽어요
    if answer is None:
        return False
    if mode == "mock":
        from app.mock import store
        with store._lock:
            latest = _snapshot(request_id, mode)
            if latest is None or _signature(latest[1], latest[2]) != _signature(current, messages):
                return False
            store.state().requests[UUID(str(request_id))].care_detail[READ] = {"token": token(current), **answer}
    else:
        from app.modules.requests import care
        with transaction() as conn:
            latest = conn.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"), {"id": request_id}).mappings().one_or_none()
            if latest is None or latest["status"] not in ("received", "assigned") or token(care.view(conn, latest)) != token(current):
                return False
            detail = {**latest["care_detail"], READ: {"token": token(current), **answer}}
            conn.execute(text("UPDATE requests SET care_detail=CAST(:detail AS jsonb) WHERE id=:id"), {"id": request_id, "detail": json.dumps(detail)})
    return True


def enqueue(background_tasks, request_ids, *, mode):
    if background_tasks is not None:
        for request_id in request_ids:
            background_tasks.add_task(read, request_id, mode=mode)


def sweep(limit=5, *, mode="db"):
    if not os.getenv("LLM_MODEL_SUPERVISOR"):
        return 0
    if mode == "mock":
        from app.mock import store
        with store._lock:
            ids = [r.id for r in store.state().requests.values() if r.type == "pickup" and r.status in ("received", "assigned")]
    else:
        with transaction() as conn:
            ids = list(conn.scalars(text("SELECT id FROM requests WHERE type='pickup' AND status IN ('received','assigned') ORDER BY created_at DESC")))
    pending = []
    for rid in ids:
        snapshot = _snapshot(rid, mode)
        if snapshot and (snapshot[0]["care_detail"].get(READ) or {}).get("token") != token(snapshot[1]):
            pending.append(rid)
            if len(pending) == limit:
                break
    return sum(read(rid, mode=mode) for rid in pending)
