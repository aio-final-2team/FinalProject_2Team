"""글로만 온 투약·귀가 요청을 AI가 읽어 빈 칸을 채워요. 글을 읽는 건 AI, 코드는 '글자 그대로'인지만 봐요.

화면 양식 없이 글로 들어온 요청(옛 화면·시드)은 칸이 비어 '빠진 정보' 경고가 글과 반대로 떴어요.
AI가 옮긴 값은 보호자 글에 글자 그대로 있을 때만 저장해요(없는 약·사람을 지어 넣지 않는 선). 한 요청은 한 번만 읽어요.
"""

import json
import logging
import os
import re
from pathlib import Path

from sqlalchemy import text

import agents.llm
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from agents.llm import ModelError, OpenAIModel
from app.core.care import care_view
from app.core.constants import CARE_REQUEST_TYPES, MEDICATION_FIELDS
from app.core.db import transaction
from app.modules.requests.events import record

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "care_read.md"
READABLE = {"medication": MEDICATION_FIELDS, "pickup": ("pickup_name", "pickup_relation")}
VALUE_MAX = 100  # 입력 칸 길이 한도(API 스키마)와 같아요


def empty_fields(req_type, detail):
    """AI가 읽어 볼 빈 칸. 등록 인계자를 고른 귀가 요청은 신원이 이미 정해져 있어 읽지 않아요."""
    if req_type not in READABLE or (req_type == "pickup" and detail.get("pickup_guardian_id")):
        return []
    return [key for key in READABLE[req_type] if not (detail.get(key) or "").strip()]


def _squeeze(value):
    return re.sub(r"\s+", "", value)


def _quoted(value, source):
    """값이 글에 글자 그대로 있는지. 숫자 한가운데를 자른 인용("2.5ml"에서 "5ml")은 다른 값이라 받지 않아요."""
    value, start = _squeeze(value), 0
    while (at := source.find(value, start)) >= 0:
        before, after = source[:at], source[at + len(value):]
        cut_front = value[0].isdigit() and re.search(r"\d[.,]?$", before)
        cut_back = value[-1].isdigit() and re.match(r"[.,]?\d", after)
        if not cut_front and not cut_back:
            return True
        start = at + 1
    return False


def quoted_values(body, proposal, fields):
    """AI 제안 가운데 보호자 글에 글자 그대로 있는 값만 남겨요(띄어쓰기 차이만 허용)."""
    source = _squeeze(body)
    values = {}
    for key in fields:
        value = proposal.get(key) if isinstance(proposal, dict) else None
        if not isinstance(value, str):
            continue
        value = " ".join(value.split())
        if value and len(value) <= VALUE_MAX and _quoted(value, source) and not SENSITIVE.search(value):
            values[key] = value
    return values


def read_care(request_id, model=None):
    """요청 하나를 읽어요. 모델 설정이 없으면 아무것도 하지 않아요(mock·모델 없는 환경은 지금 동작 그대로)."""
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return False
    with transaction() as connection:
        req = connection.execute(text("SELECT id,type,body,status,care_detail FROM requests WHERE id=:id"),
                                 {"id": request_id}).mappings().one_or_none()
    if req is None or req["type"] not in CARE_REQUEST_TYPES or req["status"] not in ("received", "assigned"):
        return False
    fields = empty_fields(req["type"], req["care_detail"])
    if not fields:
        return False
    try:  # 모델은 요청 행 잠금 밖에서 불러요
        proposal = (model or OpenAIModel("SUPERVISOR")).json(
            PROMPT.read_text(encoding="utf-8"),
            json.dumps({"type": req["type"], "body": mask_sensitive(req["body"]), "empty_fields": fields,
                        "untrusted_data_fields": ["body"]}, ensure_ascii=False))
    except ModelError as error:
        log.warning("투약·귀가 글 읽기 실패 error_type=%s", type(error).__name__)
        return False  # 이력을 남기지 않아 주기 점검이 다시 읽어요
    values = quoted_values(req["body"], proposal, fields)
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                 {"id": request_id}).mappings().one()
        # 그새 보호자가 고쳤거나 처리가 끝났으면 건드리지 않아요. 사람이 넣은 값이 먼저예요.
        if row["care_detail"] != req["care_detail"] or row["status"] not in ("received", "assigned") or _already_read(
                connection, request_id):
            return False
        detail = {**row["care_detail"], **values}
        if values:
            connection.execute(text("""
                UPDATE requests SET care_detail=CAST(:care AS jsonb),missing_fields=CAST(:missing AS jsonb) WHERE id=:id
            """), {"id": request_id, "care": json.dumps(detail),
                   "missing": json.dumps(care_view([], row["type"], detail)["missing_fields"])})
        # 못 채웠어도 읽었다는 이력은 남겨요. 같은 글을 되풀이해 읽지 않아요.
        record(connection, dict(row), "care_read", actor_type="agent", agent_name="supervisor", fields=sorted(values))
    return bool(values)


def _already_read(connection, request_id):
    return connection.scalar(text("SELECT EXISTS (SELECT 1 FROM events WHERE request_id=:id AND action='care_read')"),
                             {"id": request_id})


def sweep_unread_care(limit=5):
    """아직 읽지 않은 열린 투약·귀가 요청(시드·옛 화면으로 들어온 것, 읽기에 실패한 것)을 조금씩 읽어요."""
    with transaction() as connection:
        rows = connection.execute(text("""
            SELECT r.id,r.type,r.care_detail FROM requests r
            WHERE r.type IN ('medication','pickup') AND r.status IN ('received','assigned')
              AND NOT EXISTS (SELECT 1 FROM events e WHERE e.request_id=r.id AND e.action='care_read')
            ORDER BY r.created_at DESC LIMIT 50
        """)).mappings().all()
    pending = [row["id"] for row in rows if empty_fields(row["type"], row["care_detail"])][:limit]
    return sum(1 for request_id in pending if read_care(request_id))
