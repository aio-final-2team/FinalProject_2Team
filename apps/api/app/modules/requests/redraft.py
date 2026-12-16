"""A는 보호자 메시지 판을 감독에게 넘기고, legacy만 다시 열린 회신에 직접 적용한다."""

import logging
from dataclasses import replace

from sqlalchemy import text

from app.core.db import transaction
from app.core.request_rules import RECLASSIFY_TYPES
from app.core.schedule import KST
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.requests import commands, supervisor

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
        return "\n".join(r["body"] for r in rows), rows
    rows = connection.execute(text("""
        SELECT m.sender_type,m.body,m.created_at,u.role FROM request_messages m
        LEFT JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
        WHERE m.org_id=:org AND m.request_id=:id ORDER BY m.created_at,m.id
    """), {"org": req["org_id"], "id": req["id"]}).mappings().all()
    lines = [f"{SPEAKERS.get(row['role'], '안내') if row['sender_type'] == 'user' else '안내'}: {row['body']}"
             for row in rows]
    return "\n".join(lines), rows[-1]["created_at"] if rows else req["created_at"]


def dispatch_request(incident, ports, claim, *, lease_until, **options):
    """20에서 첫 글과 추가 글에 공통으로 사용한다. 옛 판은 분류 저장 전에 닫는다."""
    from agents.graphs.dispatch import dispatch
    from app.modules.documents import reply_service

    class Superseded(Exception):
        pass

    class VersionedRequests:
        def __getattr__(self, name):
            return getattr(ports.requests, name)

        def save_classification(self, conn, org, rid, fields):
            req = ports.requests.get_request(conn, org, rid, lock=True)
            if not reply_service.current_input(conn, req, incident.input_version):
                raise Superseded
            ports.requests.save_classification(conn, org, rid, fields)

    org = incident.org_id
    with ports.transaction() as conn:
        root = ports.store.get_dispatch(conn, org, claim.dispatch_id)
        if (root["incident_id"], root["input_version"], root["seq"], root["classroom_id"], root["child_id"],
                root["teacher_id"]) != (incident.incident_id, incident.input_version, None, incident.scope.classroom_id,
                                       incident.scope.child_id, incident.scope.teacher_id):
            raise PermissionError("분류 배정과 입력 판이 달라요")
        req = reply_service.request_input(conn, incident)
        if not reply_service.current_input(conn, req, incident.input_version):
            ports.store.register_items(conn, org, claim, ())
            return ()
    try:
        return dispatch(incident, replace(ports, requests=VersionedRequests()), claim, lease_until=lease_until,
                        body=req["body"], **options)
    except Superseded:
        with ports.transaction() as conn:
            ports.store.register_items(conn, org, claim, ())
        return ()


def redraft_request(request_id):
    try:
        _redraft(request_id)
    except Exception as error:  # 다시 쓰기 실패는 빈 초안 그대로 둔다.
        log.warning("새 글 초안 다시 쓰기 실패 error_type=%s", type(error).__name__)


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

    fields = supervisor.validate_proposal(req["type"], dialogue, supervisor.classify_request(req["type"], dialogue))
    with transaction() as conn:
        if not reply_service.empty_target(conn, req, card, reopened=True):
            return
        req = commands.save_fields(conn, org, request_id, fields)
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
    result = answer.answer_for_request({**req, "body": dialogue, "created_at": last_at}, forecast=forecast)
    with transaction() as conn:
        saved = reply_service.replace_reopened(conn, req, card, result)
        if saved and req["type"] == "complaint":
            attach_law_evidence(conn, saved, req, prefetched, result)
