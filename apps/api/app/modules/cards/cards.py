"""카드 결정은 접수 → 연결 배정 → 카드 → 시간 자원 순으로 잠그고 한 번에 저장해요."""

import json
import logging
from contextlib import contextmanager
from copy import deepcopy

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.orchestration import flow_audit
from app.core import scope
from app.core.consultation_video import booking_mode
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.constants import (CARE_REQUEST_TYPES, CLASS_HANDOVER_REASON, DIRECTOR_NOTE_FIRST, NOTE_ON_CLOSED,
                                NOTE_ON_REPORT, NOTE_ON_UNCERTAIN, REASSIGN_AFTER_INSTRUCTION)
from app.core.request_rules import RECLASSIFY_TYPES, my_turn, wrap_up_left
from app.core.schedule import due_at
from app.modules.cards import commands, ports, reply_audit
from app.modules.consultations import commands as schedule
from app.modules.consultations import bookings, preparation
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, HoldCode
from app.modules.requests import commands as intake
from app.modules.requests.agent_stub import new_card, open_director_report
from app.modules.consultations.slots import propose_slots
from app.modules.requests.events import record, set_status
from app.modules.requests.requests import _expire, _lock, _slot_candidates
from app.modules.memories.memories import remember_rejection

log = logging.getLogger(__name__)


def _answers_report(card, req):
    """담임이 올린 보고에 원장이 답하는 자리인지. 그 밖의 글에서는 원장이 말만 남기고 아무것도 정하지 않아요."""
    return bool(req and card["kind"] == "director_report" and card["status"] in ("pending", "in_review")
                and req["status"] == "escalated")


def _lock_items(conn, card, req, decision):
    if decision == "instruct" and not (_answers_report(card, req) or req and card["kind"] == "director_report" and commands.after_booking(conn, card, req)):
        return [], []  # 말만 남기므로 AI가 일하는 중이거나 멈춰 둔 글에도 되고, 멈춘 까닭도 풀지 않아요.
    org = card["org_id"]
    links = conn.execute(text("""
        SELECT dispatch_id,kind,purpose FROM agent_reviews
        WHERE org_id=:org AND card_id=:card ORDER BY dispatch_id,id
    """), dict(org=org, card=card["id"])).mappings().all()
    if not links:
        if req and store.started_design(conn, "request", req["id"]) == "a":
            if card["status"] == "rejected":
                raise ApiError(409, "ALREADY_DECIDED")
            raise ApiError(409, "INVALID_TRANSITION")
        return [], []
    ids = sorted({r["dispatch_id"] for r in links})
    inputs = commands.parent_inputs(conn, org, req["id"]) if req else []
    for key in ids:
        item = store.get_dispatch(conn, org, key, lock=True)
        if item["status"] == "open" or (req and ports.request_id(item) != req["id"]):
            if decision == "reassign" and item["status"] == "open":
                raise ApiError(409, "INVALID_TRANSITION", "AI가 글을 확인하는 중이에요. 잠시 뒤 다시 눌러 주세요.")
            raise ApiError(409, "INVALID_TRANSITION")
        if commands.behind(item, inputs):
            if decision == "reassign":
                raise ApiError(409, "CARD_VERSION_CONFLICT", "보호자가 새 글을 남겨 정리하는 중이에요. 잠시 뒤 다시 눌러 주세요.",
                               current_version=card["version"])
            raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=card["version"])
    if decision == "reassign":
        # 같은 글의 다른 질문(형제 배정)을 아직 AI가 읽는 중이면 담당이 갈라지지 않게 막아요.
        if conn.scalar(text("""
            SELECT EXISTS (
                SELECT FROM agent_dispatch d
                JOIN agent_dispatch o ON (o.org_id,o.incident_id,o.input_version)=(d.org_id,d.incident_id,d.input_version)
                WHERE d.org_id=:org AND d.id=ANY(:ids) AND o.id<>d.id AND o.seq IS NOT NULL AND o.status='open'
            )
        """), dict(org=org, ids=ids)):
            raise ApiError(409, "INVALID_TRANSITION", "AI가 글을 확인하는 중이에요. 잠시 뒤 다시 눌러 주세요.")
        # 보내기를 막는 보류는 그대로 두고 담당만 바꿔요. 멈춘 상태는 새 담당에게 그대로 이어져요.
        return [dict(row) for row in links], []
    # shortcut: 배정 주인이 미해제 사유 조회를 제공하면 이 읽기만 교체한다. escalated에도 보류가 남을 수 있다.
    holds = conn.execute(text("""
        SELECT id,code FROM agent_holds WHERE org_id=:org AND dispatch_id=ANY(:ids) AND released_at IS NULL
    """), dict(org=org, ids=ids)).all()
    releasable = {"reclassify": HoldCode.RISK, "instruct": HoldCode.OUT_OF_SCOPE}
    # 근거가 모자라 멈춘 글(H3)도 선생님이 까닭을 적어 거절하고(dismiss) 미뤄 두고(hold) 다시 꺼내고(resume) 위험을 정할(reclassify) 수 있어요. 근거는 고친 답을 보낼 때 풀려요.
    if decision == "instruct" and any(h.code == HoldCode.RISK for h in holds):
        raise ApiError(409, "INVALID_TRANSITION", NOTE_ON_UNCERTAIN)
    if any(h.code != releasable.get(decision)
           and not (h.code == HoldCode.ANSWER_GAP
                    and decision in ("edit_approve", "escalate", "instruct", "reject", "dismiss", "hold", "resume", "reclassify")) for h in holds):
        raise ApiError(409, "INVALID_TRANSITION")
    # 원장 보고·지시·재초안 요청은 근거를 보완하지 않으므로 H3을 유지해요.
    return [dict(row) for row in links], [h.id for h in holds
                                        if h.code == releasable.get(decision) or decision == "edit_approve"]


@contextmanager
def locked(user, card_id, *, decision=None):
    try:
        with transaction() as connection:
            initial = scope.card_in_scope(user, card_id, decision=decision, connection=connection)
            req = _lock(connection, initial["request_id"]) if initial["request_id"] else None
            links, risk_holds = _lock_items(connection, initial, req, decision)
            if req:
                req = _expire(connection, req)
                connection.execute(
                    text("SELECT id FROM cards WHERE request_id=:id ORDER BY id FOR NO KEY UPDATE"), {"id": req["id"]}
                ).all()
            card = commands.get_card(connection, user.org_id, card_id, lock=True)
            if card["request_id"] != initial["request_id"]:
                raise ApiError(409, "INVALID_TRANSITION")
            if not connection.scalar(text("""
                SELECT is_active FROM users WHERE org_id=:org AND id=:id AND role=:role FOR SHARE
            """), dict(org=user.org_id, id=user.id, role=user.role)):
                raise ApiError(403, "FORBIDDEN_ROLE")
            current = scope.card_in_scope(user, card_id, decision=decision, connection=connection)
            # 교사의 결정은 현재 담당만 허용하고, 미배정 카드에는 기존 처리 규칙을 적용한다.
            if not my_turn(user, card["assignee_id"]):
                raise ApiError(403, "FORBIDDEN_ROLE")
            card.update(classroom_id=current["classroom_id"], links=links, risk_holds=risk_holds)
            yield connection, card, req
    except IntegrityError as error:
        if error.orig.sqlstate == "23505" and error.orig.diag.constraint_name == "approvals_card_id_card_version_key":
            raise ApiError(409, "ALREADY_DECIDED") from error
        if error.orig.sqlstate == "23514" and "complete without parent confirmation" in str(error.orig):
            raise ApiError(409, "REASON_REQUIRED") from error
        raise


def version(connection, card, value, approval=True):
    if card["status"] not in ("done", "rejected") and connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM approvals WHERE card_id=:id AND decision='instruct' AND card_version>=:v)
    """), {"id": card["id"], "v": value}):
        # 화면을 열어 둔 사이 원장이 말을 남겼어요. 담임이 못 보고 답을 보내지 않게 그 까닭으로 멈춰요.
        raise ApiError(409, "CARD_VERSION_CONFLICT", DIRECTOR_NOTE_FIRST, current_version=card["version"],
                       director_instruction=True)
    if approval and connection.scalar(
        text("SELECT EXISTS (SELECT 1 FROM approvals WHERE card_id=:id AND card_version=:v)"),
        {"id": card["id"], "v": value},
    ):
        raise ApiError(409, "ALREADY_DECIDED")
    if value != card["version"]:
        raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=card["version"])


def touch(connection, card, status=None):
    card.update(
        connection.execute(
            text("""
        UPDATE cards SET status=:status,version=version+1,updated_at=clock_timestamp(),
            closed_at=CASE WHEN :status IN ('done','rejected') THEN clock_timestamp() ELSE NULL END,
            hold_until=:hold,draft=CAST(:draft AS jsonb) WHERE id=:id RETURNING *
    """),
            {
                "id": card["id"],
                "status": status or card["status"],
                "hold": card["hold_until"],
                "draft": json.dumps(card["draft"]),
            },
        )
        .mappings()
        .one()
    )

    if status in ("done", "rejected") and (card["request_id"] or card["subject_type"] == "daily_note_batch"):
        connection.execute(text("""
            UPDATE agent_reviews SET status=:status,version=version+1,updated_at=clock_timestamp()
            WHERE org_id=:org AND card_id=:id AND status<>:status
        """), dict(org=card["org_id"], id=card["id"], status=status))


def reopen(connection, card):
    """끝난 카드를 승인 이력은 두고 다시 열어요. 배정과 이어진 검토도 같이 열어요."""
    card["hold_until"] = None
    touch(connection, card, "pending")
    connection.execute(text("""
        UPDATE agent_reviews SET status='pending',version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND card_id=:id AND status IN ('done','approved')
    """), dict(org=card["org_id"], id=card["id"]))


def approval(connection, card, user, decision, reason_code=None, reason_text=None, edited_content=None):
    connection.execute(
        text("""
        INSERT INTO approvals (card_id,org_id,card_version,decided_by,decision,reason_code,reason_text,edited_content)
        VALUES (:id,:org,:v,:user,:decision,:code,:reason,CAST(:edited AS jsonb))
    """),
        {
            "id": card["id"],
            "org": card["org_id"],
            "v": card["version"],
            "user": user.id,
            "decision": decision,
            "code": reason_code,
            "reason": reason_text,
            "edited": json.dumps(edited_content) if edited_content is not None else None,
        },
    )


def result(card, req, next_card=None):
    return {
        "card": {k: card[k] for k in ("id", "status", "version")},
        "request": {k: req[k] for k in ("id", "status", "parent_confirmed_at")} if req else None,
        "next_card_id": next_card["id"] if next_card else None,
    }


def _resume_graph_after_commit(card, background_tasks=None):
    if card.get("links") or not card.get("graph_thread_id") or card["status"] not in ("done", "rejected"):
        return
    if background_tasks is not None:
        background_tasks.add_task(_resume_graph_after_commit, card)
        return
    try:
        from app.modules.requests.graph_agent import try_resume
        try_resume(card["id"])
    except Exception as error:  # noqa: BLE001 - 승인 커밋은 유지하고 주기 점검에서 다시 전달한다
        log.warning("승인 뒤 그래프 전달 실패 error_type=%s", type(error).__name__)


def report(connection, req, source):
    if source["links"]:
        org, key = req["org_id"], source["links"][0]["dispatch_id"]
        reports = [r for r in commands.reviews(connection, org, key) if r["kind"] == "director_report"]
        for row in reports:
            if row["card_id"]:
                existing = commands.get_card(connection, org, row["card_id"])
                if existing["status"] not in ("done", "rejected"):
                    return existing
        draft = CardDraft("director_report", "human", {"summary": "교직원이 확인을 요청했어요"})
        if any(r["purpose"] == "human" and r["card_id"] for r in reports):
            draft = CardDraft("director_report", f"manual:{source['id']}:{source['version']}", draft.payload)
        review = commands.save_review(connection, org, key, draft)
        row = next(r for r in commands.reviews(connection, org, key) if r["id"] == review)
        if not row["assignee_id"]:
            return None
        cid = row["card_id"] or commands.save_card(connection, org, key, draft)
        return commands.get_card(connection, org, cid)

    existing = open_director_report(connection, req)
    if existing:
        return dict(existing)
    director = connection.scalar(
        text("SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
        {"org": req["org_id"]},
    )
    if director is None:
        raise ApiError(409, "INVALID_TRANSITION")
    return new_card(connection, req, "director_report", director, {"summary": req["body"][:60]})


def _escalate(conn, req, card, actor):
    target = report(conn, req, card)
    # 09는 공개 원장 카드를 만들면서 escalated 이력과 알림을 이미 남긴다.
    action = "assigned" if card["links"] and target else "escalated"
    set_status(conn, req, "escalated", action=action, reason="manual", **actor)
    return target


def close_written(connection, req):
    """상담을 취소하면 확정한 뒤 이어 쓴 글의 답장 카드도 닫아요. 닫힌 상담에는 답을 보낼 수 없어요."""
    for card in connection.execute(text("""
        SELECT * FROM cards WHERE request_id=:id AND kind='reply_draft' AND status IN ('pending','in_review','unassigned')
        ORDER BY id FOR NO KEY UPDATE
    """), {"id": req["id"]}).mappings().all():
        touch(connection, dict(card), "rejected")


def close_reports(connection, req, card):
    """예약 확정·반려 때 아직 열린 원장 보고 카드도 함께 닫아요."""
    for report_card in connection.execute(text("""
        SELECT * FROM cards WHERE request_id=:id AND kind='director_report' AND status NOT IN ('done','rejected')
    """), {"id": req["id"]}).mappings().all():
        if card["links"] and not _related(connection, card, report_card["id"]):
            continue
        touch(connection, dict(report_card), "done")


def _related(conn, card, other_id):
    return conn.scalar(text("""
        SELECT EXISTS (SELECT FROM agent_reviews WHERE org_id=:org AND card_id=:card AND dispatch_id=ANY(:ids))
    """), dict(org=card["org_id"], card=other_id, ids=[r["dispatch_id"] for r in card["links"]]))


def _refill(conn, req, card, count=3, *, replacement=False):
    from datetime import datetime
    from app.core.schedule import KST
    from app.modules.consultations.slot_audit import last_wish
    from app.modules.consultations.slots import fallback_preference, wish_text

    teacher, now = card["assignee_id"], datetime.now(KST)
    # 충돌·담당 변경 중에는 외부 모델을 부르지 않고 읽어 둔 희망을 쓴다. 기록이 없으면 기존 시간 해석 대역을 쓴다.
    wish = last_wish(conn, req["org_id"], req["id"], now.date())
    if wish is None:
        wish = fallback_preference(wish_text(conn, req), now) or {}
    if not card.get("links"):
        return propose_slots(conn, req, card, teacher, explicit=wish, count=count)
    candidates = _slot_candidates(conn, req, teacher, now, wish, count)
    if replacement:
        return schedule.save_slots(conn, req["org_id"], card["id"], candidates)
    # shortcut: 15에 부분 보충 명령이 생기면 교체한다. 전체 재제안은 유효한 선택 ID까지 폐기한다.
    return schedule._insert(conn, req["org_id"], card["id"], teacher, candidates)


def _replacement(conn, req, card, draft, check):
    if not card["links"]:
        from app.modules.documents.answer import save_legacy_metadata

        replacement = new_card(conn, req, card["kind"], card["assignee_id"], draft)
        replacement.update(draft=draft, check_result=check)
        save_legacy_metadata(conn, replacement)
        return replacement
    org = req["org_id"]
    cid = None
    for link in card["links"]:
        value = CardDraft(link["kind"], link["purpose"], dict(draft, check_result=check))
        if cid is None:
            cid = commands.save_card(conn, org, link["dispatch_id"], value)
        else:
            commands.save_review(conn, org, link["dispatch_id"], value, card_id=cid)
    replacement = commands.get_card(conn, org, cid)
    if replacement["assignee_id"] != card["assignee_id"]:
        _assign_card(conn, replacement, card["assignee_id"])
    replacement["links"] = card["links"]
    return replacement


def _other_reply(connection, card):
    """같은 입력에서 아직 결정하지 않은 다른 회신을 찾는다."""
    return connection.execute(text("""
        SELECT c.* FROM cards c JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id)
        WHERE c.request_id=:request AND c.id<>:id AND c.kind='reply_draft'
          AND c.status IN ('pending','in_review','unassigned')
          AND r.input_version IN (SELECT input_version FROM agent_reviews WHERE org_id=:org AND card_id=:id)
        ORDER BY c.id LIMIT 1
    """), dict(request=card["request_id"], org=card["org_id"], id=card["id"])).mappings().first()


def _being_written(connection, card):
    """같은 글의 다른 질문에 아직 초안을 쓰고 있는지 본다. 이때 요청을 거절로 닫으면 그 질문은 담임에게 오지 않는다."""
    return connection.scalar(text("""
        SELECT EXISTS (SELECT FROM agent_reviews r JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
          JOIN agent_dispatch o ON (o.org_id,o.incident_id,o.input_version,o.work_type)=(d.org_id,d.incident_id,d.input_version,d.work_type)
          JOIN events e ON e.org_id=o.org_id AND e.request_id=:request AND e.action='assigned' AND e.detail->>'dispatch_id'=o.id::text
          WHERE r.org_id=:org AND r.card_id=:id AND o.seq IS NOT NULL AND o.status='open'
            AND e.detail->'flags'->>'intent' IS DISTINCT FROM 'notice')
    """), dict(request=card["request_id"], org=card["org_id"], id=card["id"]))


def decide(user, card_id, body, background_tasks=None):
    with locked(user, card_id, decision=body.decision) as (connection, card, req):
        version(connection, card, body.version)
        choice = body.decision
        # 담임이 원장에게 올린(escalated) 상담은 원장 지시(instruct)로만 풀어요. 확인만 하고 닫으면 요청이 멈춰요.
        consultation_report = (req and req["type"] == "consultation" and card["kind"] == "director_report"
                               and req["status"] != "escalated")
        question = req and req["type"] == "consultation" and any(r["kind"] == "needs_info" for r in card["links"])
        # 확정한 상담에 보호자가 이어 쓴 글이에요. 답하거나 답 없이 마무리하고, 예약과 요청 상태는 건드리지 않아요.
        booked = question and commands.after_booking(connection, card, req)
        valid = req is not None and req["status"] not in ("completed", "rejected")
        if consultation_report:
            valid = valid and ((choice in ("hold", "acknowledge") and card["status"] in ("pending", "in_review"))
                               or (choice in ("resume", "acknowledge") and card["status"] == "on_hold"))
        elif choice == "acknowledge":
            valid = False
        elif booked:
            valid = choice in ("approve", "edit_approve", "complete") and card["status"] in ("pending", "in_review")
        elif choice == "complete":
            valid = (
                valid
                and card["kind"] == "reply_draft"
                and card["status"] == "done"
                and wrap_up_left(req["type"], card["draft"])
                and req["status"] == "sent_or_booked"
            )
        elif choice == "resume":
            valid = valid and card["status"] == "on_hold" and req["status"] == "on_hold"
        else:
            valid = valid and card["status"] in ("pending", "in_review") and (
                req["status"] == "awaiting_review" or (question and req["status"] == "needs_info")
            )
        if card["kind"] == "director_report" and not consultation_report and choice not in ("hold", "resume"):
            valid = False
        if choice in ("approve", "edit_approve") and card["kind"] != "reply_draft":
            valid = False
        # 판단 필요는 재분류로 풀 수 있는 문의·민원만 막아요. 상담은 시간 확정 흐름 그대로예요.
        if (req and req["risk_level"] == "uncertain" and req["type"] in RECLASSIFY_TYPES
                and choice not in ("hold", "resume", "escalate")):
            valid = False
        if not valid:
            raise ApiError(409, "INVALID_TRANSITION")
        if choice == "complete" and not booked and req["parent_confirmed_at"] is None and not body.reason_text:
            raise ApiError(409, "REASON_REQUIRED")
        content = body.edited_content if choice == "edit_approve" else card["draft"]
        keep_evidence = None
        original_card = deepcopy(card)
        if choice == "edit_approve":  # 수정 승인 뒤에도 알림장·관찰 기록·투약·귀가 근거를 유지해요
            if "evidence_chunk_ids" in content:
                keep_evidence = content["evidence_chunk_ids"]
                if not isinstance(keep_evidence, list) or not all(type(x) is int for x in keep_evidence):
                    raise ApiError(422, "VALIDATION_FAILED", "근거 목록 형식이 맞지 않아요.")
                existing = set(connection.scalars(text(
                    "SELECT chunk_id FROM card_evidence WHERE org_id=:org AND card_id=:card"
                ), dict(org=user.org_id, card=card["id"])).all())
                if set(keep_evidence) - existing:
                    raise ApiError(422, "VALIDATION_FAILED", "이 카드의 근거 문서만 고를 수 있어요.")
                content = {k: v for k, v in content.items() if k != "evidence_chunk_ids"}
            content = {**content, **{key: card["draft"][key] for key in ("note_evidence", "record_evidence", "care_evidence", "photo_evidence")
                                     if card["draft"].get(key)}}
            # 본문은 그대로 두고 근거 칩만 뺀 partial 문의는 마무리 단계를 유지해요.
            if (card["draft"].get("partial") and "partial" not in content and isinstance(content.get("text"), str)
                    and content["text"].strip() == str(card["draft"].get("text") or "").strip()):
                content = {**content, "partial": True}
        if choice in ("approve", "edit_approve") and (
            not isinstance(content.get("text"), str) or not content["text"].strip()
        ):
            raise ApiError(409, "INVALID_TRANSITION")
        # 검사 AI를 못 넘은 초안은 글이 남아 있어도 그대로는 못 보내요. 담임이 지적을 보고 고친 글(edit_approve)만 나가요.
        if (card["check_result"] or {}).get("passed") is False and (
            choice == "approve"
            or (choice == "edit_approve"
                and content["text"].strip() == str((card["draft"] or {}).get("text") or "").strip())
        ):  # 화면은 글이 있으면 늘 edit_approve로 보내서, 안 고친 글도 여기서 막아야 한다(영민 리뷰 12/04)
            raise ApiError(409, "INVALID_TRANSITION")
        if choice == "edit_approve" and card["risk_holds"]:
            if content["text"].strip() == str((card["draft"] or {}).get("text") or "").strip():
                raise ApiError(409, "INVALID_TRANSITION")
            for hold in card["risk_holds"]:
                store.release_hold(connection, user.org_id, hold, user.id)
        if keep_evidence is not None:
            # 보호자에게 보였던 공개 근거만 정리하고 교직원 전용(staff) 등 내부 근거 기록은 보존해요.
            orig_text = str((original_card["draft"] or {}).get("text") or "")
            delete_public = """
                DELETE FROM card_evidence e
                USING document_chunks ch, documents d
                WHERE e.org_id=:org AND e.card_id=:card
                  AND (ch.id,ch.org_id)=(e.chunk_id,e.org_id)
                  AND (d.id,d.org_id)=(ch.document_id,ch.org_id)
                  AND d.visibility IN ('parents','all')
                  AND (d.doc_type<>'law' OR d.source<>'public_api'
                       OR (split_part(d.title,' ',1)<>'' AND strpos(:orig_text,split_part(d.title,' ',1))>0))
            """
            if keep_evidence:
                connection.execute(text(delete_public + " AND NOT (e.chunk_id=ANY(:keep))"),
                                   dict(org=user.org_id, card=card["id"], orig_text=orig_text, keep=keep_evidence))
            else:
                connection.execute(text(delete_public),
                                   dict(org=user.org_id, card=card["id"], orig_text=orig_text))
        approval(connection, card, user, choice, body.reason_code,
                 body.reason_text or ("답장 없이 마무리" if booked and choice == "complete" else None), body.edited_content)
        from app.modules.memories.records import reuse_approval
        reuse_approval(connection, req, card, user, choice, content)
        rule_after_commit = None
        if choice in ("reject", "dismiss"):
            rule_after_commit = remember_rejection(connection, user, card, choice, body.reason_code, body.reason_text)
        actor = {"card": card, "actor_type": "user", "actor_id": user.id}
        next_card = None
        if consultation_report:
            card["hold_until"] = body.hold_until if choice == "hold" else None
            touch(connection, card, {"hold": "on_hold", "resume": "pending", "acknowledge": "done"}[choice])
            record(connection, req, {"hold": "held", "resume": "resumed", "acknowledge": "report_acknowledged"}[choice],
                   reason_text=body.reason_text, **actor)
        elif booked:
            if choice != "complete":
                card["draft"] = content
                record(connection, req, "approved", **actor, **(reply_audit.approved(original_card, content) or {}))
                intake.append_message(connection, req["org_id"], req["id"], user.id, content["text"], beside=True)
            record(connection, req, "completed" if choice == "complete" else "sent", reason_text=body.reason_text, **actor)
            touch(connection, card, "done")
        elif choice in ("approve", "edit_approve"):
            card["draft"] = content
            card["status"] = "approved"
            set_status(connection, req, "approved", action="approved", **actor,
                       **(reply_audit.approved(original_card, content) or {}))
            intake.append_message(connection, req["org_id"], req["id"], user.id, content["text"])
            set_status(connection, req, "needs_info" if question else "sent_or_booked", action="sent", **actor)
            touch(connection, card, "done")
            if card["links"] and not question:
                other = _other_reply(connection, card)
                if other:
                    set_status(connection, req, "awaiting_review", action="returned", card=other)
        elif choice == "complete":
            set_status(connection, req, "completed", action="completed", reason_text=body.reason_text, **actor)
            touch(connection, card, "done")
        elif choice == "hold":
            card["hold_until"] = body.hold_until
            set_status(connection, req, "on_hold", action="held", reason_text=body.reason_text, **actor)
            touch(connection, card, "on_hold")
        elif choice == "resume":
            card["hold_until"] = None
            intake.resume(connection, req, **actor)
            touch(connection, card, "pending")
            req = _expire(connection, req)
        elif choice == "dismiss":
            if card["kind"] == "consult_slots":
                schedule.discard_slots(connection, user.org_id, card_id, chosen_only=True)
            set_status(
                connection,
                req,
                "awaiting_review" if card["links"] and (_other_reply(connection, card) or _being_written(connection, card)) else "rejected",
                action="dismissed",
                reason_code=body.reason_code,
                reason_text=body.reason_text,
                **actor,
            )
            touch(connection, card, "rejected")
            close_reports(connection, req, card)
        elif choice == "escalate":
            next_card = _escalate(connection, req, card, actor)
            touch(connection, card)
        elif choice == "reject":
            touch(connection, card, "rejected")
            set_status(
                connection,
                req,
                "assigned",
                action="rejected",
                reason_code=body.reason_code,
                reason_text=body.reason_text,
                **actor,
            )
            draft = dict(card["draft"])
            draft["no_evidence"] = True
            check = card["check_result"]
            if card["kind"] == "reply_draft":
                # 거절 뒤 재초안은 초안 없는 카드(API 5.7, T47 결정 4). 앞 카드의 검사 통과를 물려받지 않아
                # 일반 승인은 409로 막히고 담임이 직접 쓴 글(edit_approve)만 나간다.
                draft["text"] = ""
                check = None
            next_card = _replacement(connection, req, card, draft, check)
            if card["kind"] == "consult_slots":
                for cid in connection.scalars(text("""
                    SELECT id FROM cards WHERE request_id=:id AND kind='consult_slots' ORDER BY id
                """), {"id": req["id"]}):
                    if not card["links"] or cid == card_id:
                        schedule.discard_slots(connection, user.org_id, cid)
                _refill(connection, req, next_card, replacement=True)
                set_status(connection, req, "needs_info", action="info_requested", card=next_card)
            else:
                set_status(connection, req, "awaiting_review", action="drafted", card=next_card)
        response = result(card, req, next_card)
    if rule_after_commit is not None:  # 거절 규칙 제안 AI는 잠금을 푼 뒤에 불러요
        if background_tasks is not None:
            background_tasks.add_task(rule_after_commit)
        else:
            rule_after_commit()
    if choice in ("approve", "edit_approve"):
        from app.modules.memories.memories import after_approval
        if background_tasks is not None:
            background_tasks.add_task(after_approval, user, original_card, dict(req), choice, deepcopy(content))
        else:
            after_approval(user, original_card, dict(req), choice, content)
    _resume_graph_after_commit(card, background_tasks)
    return response


def rule_decision(user, rule_id, body):
    with transaction() as connection:
        values = {"id": rule_id, "org": user.org_id, "owner": user.id}
        rule = connection.execute(text("""
            SELECT * FROM memory_rules WHERE id=:id AND org_id=:org AND owner_id=:owner
        """), values).mappings().one_or_none()
        scope._checked(user, rule, rule is not None, "memory_rule", rule_id)
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                           {"key": f"memory-rule:{user.org_id}:{user.id}:{rule['reason_code']}"})
        # 일반 카드 결정·재배정과 같은 카드 → 규칙 순서예요. 범위 밖 행은 잠그지 않아요.
        card = connection.execute(text("""
            SELECT * FROM cards WHERE subject_type='memory_rule' AND subject_id=:id AND org_id=:org
              AND kind='rule_proposal' ORDER BY created_at,id LIMIT 1 FOR NO KEY UPDATE
        """), values).mappings().one_or_none()
        rule = connection.execute(text("""
            SELECT * FROM memory_rules WHERE id=:id AND org_id=:org AND owner_id=:owner FOR NO KEY UPDATE
        """), values).mappings().one()
        if body.decision == "off":
            # FR-20: 켜 둔 규칙만 끈다. 같은 거절이 다시 세 번 쌓이면 새 제안 카드로 묻는다.
            if rule["status"] != "active":
                raise ApiError(409, "INVALID_TRANSITION")
            connection.execute(text("UPDATE memory_rules SET status='off',decided_at=clock_timestamp() WHERE id=:id"),
                               {"id": rule_id})
            return {"rule": {"id": rule_id, "status": "off"}}
        if rule["status"] != "proposed" or card is None or card["status"] not in ("pending", "in_review"):
            raise ApiError(409, "INVALID_TRANSITION")
        card = dict(card)
        action = "approve" if body.decision == "activate" else "reject"
        status = "active" if body.decision == "activate" else "declined"
        # 직접 쓴 까닭(other)에서 나온 규칙은 이유 글도 남겨야 저장돼요.
        approval(connection, card, user, action, reason_code=rule["reason_code"], reason_text=rule["rule_text"])
        connection.execute(text("UPDATE memory_rules SET status=:status,decided_at=clock_timestamp() WHERE id=:id"),
                           {"id": rule_id, "status": status})
        touch(connection, card, "done")
        record(connection, None, "approved" if action == "approve" else "rejected", card=card,
               actor_type="user", actor_id=user.id)
        return {"rule": {"id": rule_id, "status": status}}


def book(user, card_id, body, background_tasks=None):
    conflict = None
    with locked(user, card_id) as (connection, card, req):
        if user.role != "teacher" or card["assignee_id"] is None:
            raise ApiError(403, "FORBIDDEN_ROLE")
        version(connection, card, body.version)
        slot = connection.execute(text("""
            SELECT * FROM consultation_slots WHERE id=:id AND card_id=:card AND org_id=:org FOR NO KEY UPDATE
        """), {"id": body.slot_id, "card": card_id, "org": user.org_id}).mappings().one_or_none()
        if slot is None:
            scope._checked(user, None, False, "slot", body.slot_id)
        if req is None or card["kind"] != "consult_slots" or req["status"] == "escalated":
            raise ApiError(409, "INVALID_TRANSITION")
        if slot["status"] != "chosen_by_parent":
            raise ApiError(409, "SLOT_NOT_CHOSEN")
        if req["status"] != "awaiting_review" or card["status"] != "pending":
            raise ApiError(409, "INVALID_TRANSITION")
        mode = booking_mode(body.mode, req["consult_mode"])
        try:
            # 배제 제약/교착으로 INSERT가 실패해도 재제안은 같은 바깥 트랜잭션에 남겨요.
            with connection.begin_nested():
                if mode == "in_person" and req["consult_mode"] == "video":
                    bookings.lock_resources(connection, [slot])
                    bookings.require_room(connection, {**slot, "request_id": req["id"]},
                                          slot["period"].lower, slot["period"].upper)
                if card["links"]:
                    preparation.book_slot(connection, user.org_id, req["id"], slot["id"], user.id, mode)
                else:
                    bookings.book_slot(connection, slot, request_id=req["id"], confirmed_by=user.id, mode=mode)
                    schedule.finish_booking(connection, user.org_id, card_id, slot["id"])
        except ApiError as error:
            # 화상으로 신청한 시간을 대면으로 바꾸려다 막힌 것이면 보호자가 고른 시간은 화상으로 아직 쓸 수 있어요.
            if error.code != "SLOT_TAKEN" or (mode == "in_person" and req["consult_mode"] == "video"):
                raise
            schedule.discard_slots(connection, user.org_id, card_id, slot_id=slot["id"])
            candidates = _refill(connection, req, card)
            touch(connection, card)
            set_status(connection, req, "needs_info", action="slot_conflict_reproposed", card=card,
                       actor_type="user", actor_id=user.id, slot_id=slot["id"],
                       new_slot_ids=[candidate["id"] for candidate in candidates])
            conflict = error
        if conflict is None:
            response = _finish_booking(connection, card, req, user)
    if conflict:
        raise conflict
    _resume_graph_after_commit(card, background_tasks)
    if card["links"] and background_tasks is not None:
        from app.core import jobs

        jobs.dispatch_prep(response["booking"]["id"], background_tasks)
    return response


def _finish_booking(connection, card, req, user):
    approval(connection, card, user, "approve")
    actor = {"card": card, "actor_type": "user", "actor_id": user.id}
    set_status(connection, req, "approved", action="approved", **actor)
    set_status(connection, req, "sent_or_booked", action="booked", **actor)
    touch(connection, card, "done")
    close_reports(connection, req, card)
    return {"booking": bookings.confirmed(connection, user.org_id, req["id"]),
            "request": result(card, req)["request"]}


def reclassify(user, card_id, body):
    with locked(user, card_id, decision="reclassify") as (connection, card, req):
        version(connection, card, body.version, approval=False)
        if req is None or req["type"] not in RECLASSIFY_TYPES or req["status"] not in ("awaiting_review", "escalated"):
            raise ApiError(409, "INVALID_TRANSITION")
        previous = req["risk_level"]
        req["risk_level"], req["risk_category"] = (
            body.risk_level,
            body.risk_category if body.risk_level == "urgent" else None,
        )
        if card["links"] and card["status"] not in ("unassigned", "pending", "in_review"):
            raise ApiError(409, "INVALID_TRANSITION")
        intake.reclassify_risk(connection, user.org_id, req["id"], req["risk_level"], req["risk_category"])
        # 위험은 접수 단위다. 누른 카드만 풀면 같은 접수의 다른 카드는 풀 단추가 없이 잠긴다.
        for hold in connection.scalars(text("""
            SELECT h.id FROM agent_holds h JOIN agent_dispatch d ON (d.org_id,d.id)=(h.org_id,h.dispatch_id)
            WHERE d.org_id=:org AND coalesce(d.followup_request_id,d.incident_id)=:id AND h.code='H6' AND h.released_at IS NULL
            ORDER BY h.id
        """), dict(org=user.org_id, id=req["id"])).all():
            store.release_hold(connection, user.org_id, hold, user.id, reason="risk_reclassified")
        for related in connection.execute(
            text("SELECT id,kind FROM cards WHERE request_id=:id"), {"id": req["id"]}
        ).mappings():
            connection.execute(
                text("UPDATE cards SET due_at=:due WHERE id=:id"),
                {
                    "id": related["id"],
                    "due": due_at(req["created_at"], req["type"], req["risk_level"], related["kind"]),
                },
            )
        reports = [dict(row) for row in connection.execute(text("""
            SELECT * FROM cards WHERE request_id=:id AND kind='director_report'
              AND status NOT IN ('done','rejected') ORDER BY id
        """), {"id": req["id"]}).mappings()]
        cleared = {}
        if previous != "urgent" and body.risk_level == "urgent":
            cleared = reply_audit.clearing(connection, req) or {}
            for reply in connection.execute(text("""
                UPDATE cards SET draft=jsonb_set(draft,'{text}','""'::jsonb),check_result=NULL
                WHERE request_id=:id AND kind='reply_draft' AND status NOT IN ('done','rejected')
                RETURNING *
            """), {"id": req["id"]}).mappings():
                if reply["id"] == card["id"]:
                    card.update(reply)
                else:
                    touch(connection, dict(reply))
        closed_target = False
        if user.role == "director" and body.risk_level == "normal":
            if card["links"] and card["kind"] == "director_report":
                # 다른 가정 이야기 같다고 답장 없이 올린 보고(uncertain)도 담임이 쓸 카드가 없어요. 이미 있으면 그 카드를 써요.
                _reply_for_report(connection, req, card)
            for report_card in reports:
                if card["links"] and not _related(connection, card, report_card["id"]):
                    continue
                touch(connection, report_card, "done")
                if report_card["id"] == card["id"]:
                    card.update(report_card)
                    closed_target = True
                # 닫은 보고 카드에도 같은 재분류 이유와 연결 이력을 남겨요.
                if report_card["id"] != card["id"]:
                    record(connection, req, "risk_reclassified", card=report_card,
                           actor_type="user", actor_id=user.id, reason=body.reason,
                           previous_risk_level=previous)
            reports = [row for row in reports if row["status"] != "done"]
        if not closed_target:
            touch(connection, card)
        set_status(
            connection,
            req,
            "escalated" if reports else "awaiting_review",
            action="risk_reclassified",
            card=card,
            actor_type="user",
            actor_id=user.id,
            reason=body.reason,
            previous_risk_level=previous,
            **cleared,
            **flow_audit.reclassified(connection, req),
        )
        if body.risk_level == "urgent":
            if card["links"]:
                _escalate(connection, req, card, dict(card=card, actor_type="user", actor_id=user.id))
            else:
                set_status(connection, req, "escalated", action="escalated", card=report(connection, req, card),
                           actor_type="user", actor_id=user.id, reason="manual")
        from app.modules.cards.card_views import staff_request

        return {"request": staff_request(connection, req)}


def _reply_for_report(connection, req, card):
    kinds = ["consult_slots"] if req["type"] == "consultation" else ["reply_draft"]
    if card["links"] and req["type"] == "consultation":
        kinds.append("reply_draft")
    candidates = connection.execute(text("""
        SELECT * FROM cards WHERE request_id=:id AND kind=ANY(:kinds)
          AND status IN ('pending','in_review','unassigned') ORDER BY created_at DESC,id DESC
    """), dict(id=req["id"], kinds=kinds)).mappings()
    # A의 빈 상담 확인 카드는 수동 회신을 대신하지 않는다. 실제 후보나 회신이 있을 때만 재사용한다.
    reply = next((r for r in candidates if not card["links"] or (
        _related(connection, card, r["id"]) and (r["kind"] == "reply_draft"
        or schedule._active(connection, req["org_id"], r["id"])))), None)
    if reply or not card["links"] or req["type"] not in (*RECLASSIFY_TYPES, "consultation"):
        return reply
    # 긴급 건은 담당 호출 없이 보고만 올라온다. 지시 뒤 사람이 직접 작성할 빈 카드만 연다.
    key = card["links"][0]["dispatch_id"]
    if store.get_dispatch(connection, req["org_id"], key)["work_type"] != req["type"]:
        return None
    kind = "needs_info" if req["type"] == "consultation" else "reply_draft"
    draft = CardDraft(kind, "manual", {"text": "", "no_evidence": True})
    cid = commands.save_card(connection, req["org_id"], key, draft)
    reply = commands.get_card(connection, req["org_id"], cid)
    if reply["status"] == "done" and commands.after_booking(connection, card, req):
        # 담임이 이미 답한 뒤에 온 지시예요. 답장 카드를 비워 다시 열어야 담임이 지시를 보고 이어 답해요.
        reply["draft"] = dict(draft.payload)
        reopen(connection, reply)
    if reply["status"] not in ("pending", "in_review", "unassigned"):
        raise ApiError(409, "INVALID_TRANSITION")
    return reply


def instruct(user, card_id, body):
    if user.role != "director":
        raise ApiError(403, "FORBIDDEN_ROLE")
    with locked(user, card_id, decision="instruct") as (connection, card, req):
        version(connection, card, body.version)
        for hold in card["risk_holds"]:
            store.release_hold(connection, user.org_id, hold, user.id, reason="director_instruction")
        if req is None:
            raise ApiError(409, "INVALID_TRANSITION")
        if card["status"] in ("done", "rejected") or req["status"] in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION", NOTE_ON_CLOSED)
        if card["kind"] != "director_report" and req["status"] == "escalated" and open_director_report(connection, req):
            raise ApiError(409, "INVALID_TRANSITION", NOTE_ON_REPORT)
        # 상담 시간을 확정한 뒤 이어 쓴 글의 보고면 예약과 요청 상태는 두고 담임 카드에만 전해요.
        booked = card["kind"] == "director_report" and commands.after_booking(connection, card, req)
        reply = _reply_for_report(connection, req, card) if booked or _answers_report(card, req) else None
        approval(connection, card, user, "instruct", reason_text=body.instruction)
        if reply is None:
            # 원장이 말만 했어요. 상태와 담당은 그대로 두고 판만 올려, 열어 둔 담임 화면이 이 말을 읽고 이어 가게 해요.
            touch(connection, card)
            record(connection, req, "instructed", card=card, actor_type="user", actor_id=user.id)
            return result(card, req)
        touch(connection, card, "done")
        pending = card["links"] and open_director_report(connection, req)
        if booked:
            record(connection, req, "instructed", card=reply, actor_type="user", actor_id=user.id)
        else:
            set_status(connection, req, "escalated" if pending else "awaiting_review",
                       action="instructed", card=reply, actor_type="user", actor_id=user.id)
        response = result(card, req)
        if reply["assignee_id"] is None:
            response.update(next_action="reassign", message=REASSIGN_AFTER_INSTRUCTION)
        return response


def _assign_card(conn, card, target):
    card.update(conn.execute(text("""
        UPDATE cards SET assignee_id=:target,status=CASE
            WHEN CAST(:target AS uuid) IS NULL AND status IN ('pending','in_review') THEN 'unassigned'
            WHEN CAST(:target AS uuid) IS NOT NULL AND status='unassigned' THEN 'pending'
            WHEN status='on_hold' AND kind='consult_slots' THEN 'in_review'
            ELSE status END
        WHERE org_id=:org AND id=:id RETURNING *
    """), dict(target=target, org=card["org_id"], id=card["id"])).mappings().one())
    conn.execute(text("""
        UPDATE agent_reviews SET assignee_id=:target,status=CASE
            WHEN CAST(:target AS uuid) IS NULL AND status IN ('pending','in_review') THEN 'unassigned'
            WHEN CAST(:target AS uuid) IS NOT NULL AND status='unassigned' THEN 'pending' ELSE status END,
            version=version+1,updated_at=clock_timestamp() WHERE org_id=:org AND card_id=:id
    """), dict(target=target, org=card["org_id"], id=card["id"]))


def _move(connection, card, req, target):
    """카드와 상담 시간을 새 담당에게 옮겨요. target이 없으면 '배정 전'이에요. 보호자가 시간을 다시 골라야 하면 True예요."""
    if card["status"] in ("done", "rejected"):  # 끝난 카드는 판과 끝난 때를 그대로 둬요
        _assign_card(connection, card, target)
        return False
    # 기한 보류 중에도 담당은 바뀔 수 있다. 같은 잠금 안에서 시간표를 검토한 뒤 원래 기한과 상태로 저장한다.
    held = card["status"] == "on_hold"
    _assign_card(connection, card, target)
    reset = False
    if target and req and card["kind"] == "consult_slots" and req["status"] not in (
            "sent_or_booked", "completed", "rejected") and not connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM consultation_bookings WHERE request_id=:id AND status='confirmed')
    """), {"id": req["id"]}):
        if card["links"]:
            remaining, reset = schedule.reassign_slots(connection, card["org_id"], card["id"])
        else:
            remaining, reset = schedule.reassign_legacy_slots(connection, card)
        while remaining:
            candidates = _refill(connection, req, card, count=min(remaining, 3))
            if not candidates:
                break
            remaining -= len(candidates)
    touch(connection, card, "on_hold" if held else None)
    return reset and not (held and card["links"])


def hand_over_class(connection, user, classroom_id, *, previous=None, arrived=None):
    """반에서 빠진 선생님(previous)의 그 반 글을 지금 담임에게 넘겨요. 담임이 없으면 '배정 전'에 둬요.
    arrived가 그 반의 담임이 됐으면 담당이 비어 있던 글을 끝난 글까지 넘겨요. 담임이 이미 있던 반이면 아무것도 옮기지 않아요."""
    target = intake.homeroom_teacher(connection, {"org_id": user.org_id, "classroom_id": classroom_id})
    if target and not connection.scalar(text("SELECT is_homeroom FROM classroom_staff WHERE classroom_id=:room AND user_id=:id"),
                                        {"room": classroom_id, "id": target}):
        target = None  # 보조 선생님만 남았어요. '배정 전'에 둬야 새 담임이 오면 그 담임에게 가요
    if arrived:
        preparation.joined(connection, user.org_id, classroom_id, arrived)
    if target == previous or arrived not in (None, target):
        return
    keys = {"org": user.org_id, "room": classroom_id, "old": previous, "new": target}
    requests = [dict(row) for row in connection.execute(text("""
        SELECT r.* FROM requests r WHERE r.org_id=:org AND r.classroom_id=:room
          AND (EXISTS (SELECT 1 FROM cards c WHERE c.org_id=r.org_id AND c.request_id=r.id AND c.kind<>'director_report'
                       AND c.assignee_id IS NOT DISTINCT FROM CAST(:old AS uuid))
            -- 요청의 담당 칸이 비어 있어도 카드에 담당이 있으면 '배정 전'이 아니에요.
            OR (r.assignee_id IS NOT DISTINCT FROM CAST(:old AS uuid) AND (r.assignee_id IS NOT NULL OR NOT EXISTS (
              SELECT 1 FROM cards c WHERE c.org_id=r.org_id AND c.request_id=r.id AND c.kind<>'director_report'
                AND c.assignee_id IS NOT NULL))))
        ORDER BY r.id FOR NO KEY UPDATE OF r
    """), keys).mappings()]
    keys["ids"] = [req["id"] for req in requests]
    # AI가 아직 초안을 쓰는 글도 새 담당의 카드로 나오게 배정과 카드 없는 검토를 같이 옮겨요.
    store.hand_over(connection, user.org_id, keys["ids"], previous, target)
    cards = [dict(row) for row in connection.execute(text("""
        SELECT c.* FROM cards c LEFT JOIN daily_note_inputs n
          ON c.subject_type='daily_note_batch' AND (n.id,n.org_id)=(c.subject_id,c.org_id)
        WHERE c.org_id=:org AND c.kind<>'director_report' AND c.assignee_id IS NOT DISTINCT FROM CAST(:old AS uuid)
          AND (c.request_id=ANY(:ids) OR n.classroom_id=:room)
        ORDER BY c.id FOR NO KEY UPDATE OF c
    """), keys).mappings()]
    connection.execute(text("""
        UPDATE agent_reviews SET assignee_id=:new,version=version+1,updated_at=clock_timestamp(),status=CASE
            WHEN CAST(:new AS uuid) IS NULL AND status IN ('pending','in_review') THEN 'unassigned'
            WHEN CAST(:new AS uuid) IS NOT NULL AND status='unassigned' THEN 'pending' ELSE status END
        WHERE org_id=:org AND incident_id=ANY(:ids) AND card_id IS NULL AND kind<>'director_report'
          AND assignee_id IS NOT DISTINCT FROM CAST(:old AS uuid)
    """), keys)
    for req in [*requests, None]:
        mine = [card for card in cards if card["request_id"] == (req and req["id"])]
        # 원장이 다른 선생님에게 맡긴 요청은 그대로 두고, 빠진 선생님 이름의 카드만 옮겨요.
        owned = req is not None and req["assignee_id"] in (previous, None)
        if owned:
            req["assignee_id"] = target
            intake.assign(connection, user.org_id, req["id"], target)
        again = []
        for card in mine:
            card["links"] = [dict(row) for row in connection.execute(text("""
                SELECT dispatch_id,kind,purpose FROM agent_reviews WHERE org_id=:org AND card_id=:id ORDER BY dispatch_id,id
            """), {"org": user.org_id, "id": card["id"]}).mappings()]
            if _move(connection, card, req, target):
                again.append(card)
        if target and req and req["type"] == "consultation":
            preparation.hand_over(connection, user.org_id, req["id"], target)
        if owned and req["status"] not in ("completed", "rejected"):
            # 요청마다 이력 하나만 남겨요. 이어 쓴 글이 이 이력의 to를 따라가고, 비어 있으면 그때 담임에게 가요.
            card = next((c for c in mine if c["status"] not in ("done", "rejected")), mine[-1] if mine else None)
            # 답이 끝난 문의처럼 새 담당이 할 일이 없으면 이력만 남겨요. 초안을 쓰는 중이면 카드가 나올 때 알려요.
            todo = req["type"] in CARE_REQUEST_TYPES or card and (
                card["status"] not in ("done", "rejected") or req["type"] in ("complaint", "consultation"))
            record(connection, req, "reassigned", card=card, actor_type="user", actor_id=user.id,
                   **{"from": str(previous) if previous else None, "to": str(target) if target else None,
                      "reason": CLASS_HANDOVER_REASON, **({} if todo else {"record_only": True})})
        for card in again:
            set_status(connection, req, "needs_info", action="info_requested", card=card)


def reassign(user, card_id, body):
    if user.role != "director":
        raise ApiError(403, "FORBIDDEN_ROLE")
    with locked(user, card_id, decision="reassign") as (connection, card, req):
        target = (
            connection.execute(
                text("SELECT id,display_name FROM users WHERE id=:id AND org_id=:org AND role='teacher' AND is_active FOR SHARE"),
                {"id": body.assignee_id, "org": user.org_id},
            )
            .mappings()
            .one_or_none()
        )
        if target is None:
            scope._checked(user, None, False, "assignee", body.assignee_id)
        # 답을 보냈거나 상담을 잡은 뒤 담임이 빠져 '배정 전'이 된 글은 마무리할 선생님을 정할 수 있어요.
        left = (card["status"] == "done" and card["assignee_id"] is None and req is not None
                and req["status"] == "sent_or_booked")
        if card["kind"] == "director_report":
            raise ApiError(409, "INVALID_TRANSITION", "원장 보고 카드는 담당을 바꿀 수 없어요.")
        if card["kind"] == "rule_proposal":
            raise ApiError(409, "INVALID_TRANSITION", "규칙 제안 카드는 담당을 바꿀 수 없어요.")
        if card["status"] in ("done", "rejected") and not left:
            raise ApiError(409, "INVALID_TRANSITION", "이미 끝난 글은 담당을 바꿀 수 없어요.")
        previous = card["assignee_id"]
        if card["links"] and previous == target["id"]:
            raise ApiError(409, "ALREADY_DECIDED", "이미 그 선생님이 맡고 있어요.")
        if req:
            req["assignee_id"] = target["id"]
            intake.assign(connection, user.org_id, req["id"], target["id"])
        if card["links"]:
            connection.execute(text("""
                UPDATE agent_dispatch SET teacher_id=:target,updated_at=clock_timestamp()
                WHERE org_id=:org AND id=ANY(:ids)
            """), dict(org=user.org_id, target=target["id"], ids=sorted({r["dispatch_id"] for r in card["links"]})))
        # 멈춘 상태(agent_holds)는 풀지 않고 새 담당에게 그대로 이어져요.
        reset = _move(connection, card, req, target["id"])
        if left:
            preparation.hand_over(connection, user.org_id, req["id"], target["id"])
        record(
            connection,
            req,
            "reassigned",
            card=card,
            actor_type="user",
            actor_id=user.id,
            **{"from": str(previous) if previous else None, "to": str(target["id"]), "reason": body.reason},
        )
        if reset:
            set_status(connection, req, "needs_info", action="info_requested", card=card)
        return {"card": {"assignee": dict(target), "version": card["version"]}}


def stream(user, card_id):
    from app.modules.cards.streams import stream as replay

    return replay(user, card_id)
