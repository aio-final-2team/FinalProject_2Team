"""글로만 온 투약·귀가 요청을 AI가 읽어 빈 칸을 채워요. 글을 읽는 건 AI, 코드는 '글자 그대로'인지만 봐요.

화면 양식 없이 글로 들어온 요청(옛 화면·시드)은 칸이 비어 '빠진 정보' 경고가 글과 반대로 떴어요.
AI가 옮긴 값은 보호자 글에 글자 그대로 있을 때만 저장해요(없는 약·사람을 지어 넣지 않는 선). legacy는 한 요청을 한 번만 읽고, A의 새 글은 알림장 담당이 읽어요. 읽었다는 표시와 AI가 채운 칸 이름은 care_detail.ai_read_fields에 남겨요(이력 제약·DB 판을 바꾸지 않아요).
"""

import json
import logging
import os
import re
from itertools import islice
from pathlib import Path

from sqlalchemy import text

import agents.llm
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from agents.ask import Door
from agents.llm import ModelError
from app.core.care import care_view
from app.core.constants import CARE_REQUEST_TYPES, MEDICATION_FIELDS
from app.core.db import transaction
from app.modules.orchestration import store
from app.modules.requests.supervisor import about

log = logging.getLogger(__name__)
PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "care_read.md"
READABLE = {"medication": MEDICATION_FIELDS, "pickup": ("pickup_name", "pickup_relation")}
READ_MARK = "ai_read_fields"  # 읽은 요청 표시이자 AI가 채운 칸 이름. 응답(CareOut)에는 나가지 않아요
VALUE_MAX = 100  # 입력 칸 길이 한도(API 스키마)와 같아요


def empty_fields(req_type, detail):
    """AI가 읽어 볼 빈 칸. 등록 인계자를 고른 귀가 요청은 신원이 이미 정해져 있어 읽지 않아요."""
    if req_type not in READABLE or READ_MARK in detail or (req_type == "pickup" and detail.get("pickup_guardian_id")):
        return []
    return [key for key in READABLE[req_type] if not (detail.get(key) or "").strip()]


def _plain(char):
    return char.isascii() and char.isalnum()


def _squeeze(value):
    return re.sub(r"\s+", "", value)


def _quoted(value, body):
    """값이 글에 글자 그대로 있는지. 숫자나 단위를 잘라 온 인용은 다른 값이라 받지 않아요.
    "2.5ml"에서 "5ml"(앞을 자름)·"2.5"(단위를 뗌)·"2.5m"(단위 중간)은 모두 버려요. 투약 용량은 단위까지 원문 그대로여야 해요.
    잘렸는지는 띄어쓰기가 있는 원문에서 봐요. "12ml 12시 30분"처럼 띄어쓰기로 나뉜 두 값은 잘린 값이 아니에요."""
    value, start = _squeeze(value), 0
    places = [i for i, char in enumerate(body) if not char.isspace()]
    source = "".join(body[i] for i in places)
    while (at := source.find(value, start)) >= 0:
        before, after = body[:places[at]], body[places[at + len(value) - 1] + 1:]
        # 띄어 써도 앞이 숫자면("2. 5ml") 한 값일 수 있고, 숫자로 끝난 값 뒤의 글자("2.5 ml")는 뗀 단위일 수 있어 버려요
        cut_front = _plain(value[0]) and re.search(r"[0-9A-Za-z][.,]?\Z|[0-9][.,]?\s+\Z", before)
        # "12:30에"처럼 시:분은 그 자체로 끝난 값이라 뒤의 조사를 단위로 보지 않아요
        unit = value[-1].isdigit() and not re.search(r"(?<!\d)\d{1,2}:\d{2}$", value) and after.lstrip()[:1].isalnum()
        cut_back = unit or (_plain(value[-1]) and re.match(r"[.,]?[0-9A-Za-z]", after))
        if not cut_front and not cut_back:
            return True
        start = at + 1
    return False


def quoted_values(body, proposal, fields):
    """AI 제안 가운데 보호자 글에 글자 그대로 있는 값만 남겨요(띄어쓰기 차이만 허용)."""
    values = {}
    for key in fields:
        value = proposal.get(key) if isinstance(proposal, dict) else None
        if not isinstance(value, str):
            continue
        value = " ".join(value.split())
        if value and len(value) <= VALUE_MAX and _quoted(value, body) and not SENSITIVE.search(value):
            values[key] = value
    return values


def propose(req_type, body, fields, model):
    proposal = model.json(
        PROMPT.read_text(encoding="utf-8"),
        json.dumps({"type": req_type, "body": mask_sensitive(body), "empty_fields": fields,
                    "untrusted_data_fields": ["body"]}, ensure_ascii=False))
    return quoted_values(body, proposal, fields)


def read_care(request_id, model=None):
    """요청 하나를 읽어요. 모델 설정이 없으면 아무것도 하지 않아요(mock·모델 없는 환경은 지금 동작 그대로)."""
    if model is None and not os.getenv("LLM_MODEL_SUPERVISOR"):
        return False
    with transaction() as connection:
        req = connection.execute(text("SELECT id,org_id,child_id,type,body,status,care_detail FROM requests WHERE id=:id"),
                                 {"id": request_id}).mappings().one_or_none()
        if req is None or req["type"] not in CARE_REQUEST_TYPES or req["status"] not in ("received", "assigned"):
            return False
        if store.started_design(connection, "request", request_id) != "legacy":
            return False
    fields = empty_fields(req["type"], req["care_detail"])
    if not fields:
        return False
    try:  # 모델은 요청 행 잠금 밖에서 불러요
        values = propose(req["type"], req["body"], fields, Door("투약·귀가 읽기", about(req), model=model, retry=True))
    except ModelError as error:
        log.warning("투약·귀가 글 읽기 실패 error_type=%s", type(error).__name__)
        return False  # 이력을 남기지 않아 주기 점검이 다시 읽어요
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                 {"id": request_id}).mappings().one_or_none()
        # 그새 지워졌거나(QA 초기화·탈퇴) 보호자가 고쳤거나 처리가 끝났으면 건드리지 않아요. 사람이 넣은 값이 먼저예요.
        if row is None or row["care_detail"] != req["care_detail"] or row["status"] not in ("received", "assigned"):
            return False
        # 못 채웠어도 읽었다는 표시(ai_read_fields)는 남겨요. 같은 글을 되풀이해 읽지 않아요.
        detail = {**row["care_detail"], **values, READ_MARK: sorted(values)}
        connection.execute(text("""
            UPDATE requests SET care_detail=CAST(:care AS jsonb),missing_fields=CAST(:missing AS jsonb) WHERE id=:id
        """), {"id": request_id, "care": json.dumps(detail),
               "missing": json.dumps(care_view([], row["type"], detail)["missing_fields"])})
    return bool(values)


def sweep_unread_care(limit=5):
    """아직 읽지 않은 열린 투약·귀가 요청(시드·옛 화면으로 들어온 것, 읽기에 실패한 것)을 조금씩 읽어요."""
    with transaction() as connection:
        query = text("""
            SELECT r.id,r.type,r.care_detail FROM requests r
            WHERE r.type IN ('medication','pickup') AND r.status IN ('received','assigned')
              AND NOT (r.care_detail ? 'ai_read_fields')
            ORDER BY r.created_at DESC
        """).execution_options(yield_per=50)
        # shortcut: 배정 일괄 조회가 생기면 건별 시작 경로 확인을 대체한다.
        with connection.execute(query) as rows:
            legacy = (row for row in rows.mappings() if store.started_design(connection, "request", row["id"]) == "legacy")
            unread = (row["id"] for row in islice(legacy, 50) if empty_fields(row["type"], row["care_detail"]))
            pending = list(islice(unread, limit))
    return sum(1 for request_id in pending if read_care(request_id))
