"""투약·귀가를 보낸 뒤 보호자가 이어 쓴 마지막 글이 지금 칸과 어긋나는지 AI가 읽어요.

칸은 바꾸지 않아요. 읽은 답만 이력에 남기고, 화면은 어긋났거나 아직 못 읽은 글을 칸보다 먼저 보여 줘요.
"""

import json
import logging
import os
from pathlib import Path

from sqlalchemy import text

import agents.llm
from agents.ask import Door
from agents.dates import dated
from agents.guardrails.injection import hide_suspicious
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import ModelError
from app.core.care import RELATIONS, input_detail
from app.core.constants import CARE_REQUEST_TYPES
from app.core.db import transaction
from app.core.schedule import KST
from app.modules.requests import care, care_read
from app.modules.requests.events import record

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "last_word.md"
LABELS = {"pickup_method": "하원 방법", "pickup_name": "오는 분", "pickup_relation": "관계", "pickup_time": "시간",
          "medication_name": "약", "medication_dose": "양", "medication_time": "먹일 때"}


def _shown(req_type, values):
    """선생님 화면에 보이는 칸 이름과 값이에요."""
    methods = {"bus": "통학버스", "person": "직접 하원"}
    return {LABELS[key]: (methods.get(values.get(key) or "person", values.get(key)) if key == "pickup_method"
                          else RELATIONS.get(values.get(key), values.get(key))) or None
            for key in (*input_detail(req_type), *(("pickup_method",) if req_type == "pickup" else ())) if key in LABELS}


def differs(req_type, body, now, then, model, *, sent, day):
    """이 글이 지금 칸과 어긋나면 True, 아니면 False, 답을 믿을 수 없으면 None이에요. then은 글을 쓸 때의 칸,
    sent는 글을 쓴 날, day는 이 부탁을 할 날이에요."""
    now, then, seen = _shown(req_type, now), _shown(req_type, then), hide_suspicious(body)
    data = {"type": req_type, "text": mask_sensitive(seen), "written_on": dated(sent), "care_date": dated(day) if day else None,
            "fields_when_written": then, "fields_now": now,
            "changed_after_text": [{"field": key, "from": then[key], "to": now[key]} for key in now if then[key] != now[key]],
            "untrusted_data_fields": ["text", "fields_when_written", "fields_now", "changed_after_text"]}
    answer = model.json(PROMPT.read_text(encoding="utf-8"), json.dumps(data, ensure_ascii=False))
    value = answer.get("differs") if isinstance(answer, dict) else None
    if not isinstance(value, bool) or not value and seen != body:  # 가린 문장이 있으면 안 어긋난다고 말할 수 없어요
        return None
    return value


def _unread(connection, request_id, *, lock=False):
    req = connection.execute(text(f"SELECT * FROM requests WHERE id=:id{' FOR NO KEY UPDATE' if lock else ''}"),
                             {"id": request_id}).mappings().one_or_none()
    if req is None or req["type"] not in CARE_REQUEST_TYPES or req["status"] not in ("received", "assigned"):
        return None, None
    current = care.view(connection, req)
    last = current["last_word"]
    return (req, current) if last and last["differs"] is None else (None, None)


def read(request_id, model=None):
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return None
    with transaction() as connection:
        req, current = _unread(connection, request_id)
        if req is None:
            return None
        _, about = care_read.reading_about(connection, req)
    last, said_over = current["last_word"], req["care_detail"].get("said_over") or {}
    then = said_over["fields"] if said_over.get("message_id") == last["message_id"] else current
    try:  # 모델은 요청 행 잠금 밖에서 불러요
        value = differs(req["type"], last["body"], current, then, Door("투약·귀가 읽기", about, model=model, retry=True),
                        sent=last["sent_at"].astimezone(KST).date(), day=current["care_date"])
    except ModelError as error:
        log.warning("이어 쓴 마지막 글 읽기 실패 error_type=%s", type(error).__name__)
        return None
    if value is None:
        return None
    with transaction() as connection:
        row, latest = _unread(connection, request_id, lock=True)
        if row is None or latest["version"] != current["version"]:
            return None
        record(connection, row, "checked", actor_type="agent", agent_name="supervisor",
               last_word_differs=value, version=current["version"])
    return value
