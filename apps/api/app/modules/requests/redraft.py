"""A는 보호자 메시지 판을 감독에게 넘기고, legacy만 다시 열린 회신에 직접 적용한다."""

from app.modules.memories.records import dialogue_read
import logging
from dataclasses import replace

from app.core.pii_fields import pii_text
from sqlalchemy import text

from app.core.db import transaction
from app.core.constants import MEMORY_DIALOGUE_MAX_CHARS
from app.core.request_rules import RECLASSIFY_TYPES
from app.core.schedule import KST
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.requests import audit, commands

log = logging.getLogger(__name__)
SPEAKERS = {"parent": "보호자", "teacher": "선생님", "director": "선생님"}


def _reopened(card):
    return (card is not None and card["status"] in ("pending", "unassigned")
            and "previous_text" in card["draft"] and not card["draft"].get("text"))


def conversation(connection, req, *, input_version=None):
    """A의 근거 위치는 발신자 접두어 없이 해당 메시지까지 줄바꿈 하나로 이은 원문 기준이다."""
    if input_version is not None:
        rows = commands.messages(connection, req["org_id"], req["id"])
        rows = [r for r in rows if r["id"] <= input_version]
        if not rows or rows[-1]["id"] != input_version or rows[-1]["sender_role"] != "parent":
            raise ValueError("보호자의 입력 판이 아니에요")
        dialogue_read(req, rows, "\n".join(r["body"] for r in rows), min(MEMORY_DIALOGUE_MAX_CHARS, len("\n".join(r["body"] for r in rows))), "a")
        return "\n".join(r["body"] for r in rows), rows
    rows = connection.execute(pii_text("""
        SELECT m.sender_type,m.body,m.created_at,u.role FROM request_messages m
        LEFT JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
        WHERE m.org_id=:org AND m.request_id=:id ORDER BY m.created_at,m.id
    """, reads=('request_messages.body',)), {"org": req["org_id"], "id": req["id"]}).mappings().all()
    lines = [f"{SPEAKERS.get(row['role'], '안내') if row['sender_type'] == 'user' else '안내'}: {row['body']}"
             for row in rows]
    dialogue_read(req, rows, "\n".join(lines), len("\n".join(lines)), "legacy")
    return "\n".join(lines), rows[-1]["created_at"] if rows else req["created_at"]


def recheck_reply(conn, scope, result):
    """검토와 공개 카드가 같은 검증 결과를 저장하도록 원문을 다시 읽는다."""
    from agents.compare.holds import answer_gap
    from agents.graphs import answer
    from agents.graphs.role_tools import stopped
    from app.modules.documents import reply_service

    for index, draft in enumerate(result.cards):
        if draft.kind != "reply_draft" or not (evidence := draft.payload.get("evidence")):
            continue
        try:
            # shortcut: 관찰 조회에 잠금 옵션이 생기면 재검증부터 커밋까지 삭제도 막는다.
            reply_service._verify(conn, scope, result.item.work_type, evidence)
        except ValueError:
            fallback = answer.fallback([], answer.MISQUOTED)
            payload = dict(text="", evidence=[], no_evidence=True, conflict=False, check_result=fallback["check_result"])
            if "previous_text" in draft.payload:
                payload["previous_text"] = draft.payload["previous_text"]
            empty = replace(draft, payload=payload)
            drafts = result.cards[:index] + (empty,) + result.cards[index + 1:]
            result = stopped(replace(result, cards=drafts), answer_gap(payload))
    return result


def redraft_request(request_id):
    try:
        _redraft(request_id)
    except Exception as error:  # 다시 쓰기 실패는 빈 초안 그대로 둔다.
        log.warning("새 글 초안 다시 쓰기 실패 error_type=%s", type(error).__name__, exc_info=(type(error), None, None))


def _redraft(request_id):
    from app.modules.documents import answer, reply_service
    from app.modules.documents.public_sources import attach_law_evidence, prefetch_public, question_forecast
    from app.modules.requests.agent_stub import escalate_request

    with transaction() as conn:
        if store.started_design(conn, "request", request_id) == "a":
            return  # 08이 이미 메시지 ID로 감독에게 배정했다.
        event = conn.execute(text("""
            SELECT org_id,card_id FROM events WHERE request_id=:id AND action='returned' AND card_id IS NOT NULL
            ORDER BY id DESC LIMIT 1
        """), dict(id=request_id)).first()
        if not event:
            return
        org = event.org_id
        req = commands.get_request(conn, org, request_id)
        card = cards.get_card(conn, org, event.card_id)
        if (req["type"] not in RECLASSIFY_TYPES or req["status"] not in ("awaiting_review", "escalated")
                or req["risk_level"] == "urgent" or not _reopened(card)):
            return
        dialogue, last_at = conversation(conn, req)

    fields = audit.classify(req, dialogue)
    with transaction() as conn:
        if not reply_service.empty_target(conn, req, card, reopened=True):
            return
        req = commands.save_fields(conn, org, request_id, fields)
        audit.rechecked(conn, req, fields)
        if req["risk_level"] in ("urgent", "uncertain"):
            director = conn.scalar(text("""
                SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
            """), dict(org=org))
            if director:
                escalate_request(conn, {**req, "body": dialogue}, director,
                                 draft={"risk_reason": fields["risk_reason"]} if fields.get("risk_reason") else None)
    if req["risk_level"] == "urgent" or not answer.graph_enabled():
        return
    today = last_at.astimezone(KST).date()
    prefetched = prefetch_public(req["type"], dialogue, req["topic_key"], today, with_forecast=False,
                                 risk_category=req["risk_category"])
    forecast = question_forecast(org, dialogue, today) if req["type"] == "inquiry" and not answer.writing.gather_on() else None
    result = reply_service.legacy_answer({**req, "body": dialogue, "created_at": last_at}, forecast=forecast)
    with transaction() as conn:
        saved = reply_service.replace_reopened(conn, req, card, result)
        if saved and req["type"] == "complaint":
            attach_law_evidence(conn, saved, req, prefetched, result)
