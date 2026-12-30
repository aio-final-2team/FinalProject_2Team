"""교직원 카드 결정. 판 검사부터 이력·알림까지 같은 잠금 안에서 처리한다."""

from uuid import uuid4

from app.core import consultation_video as rules
from app.core.errors import ApiError
from app.core.constants import (CARE_REQUEST_TYPES, CLASS_HANDOVER_REASON, DIRECTOR_NOTE_FIRST, NOTE_ON_CLOSED,
                                NOTE_ON_REPORT, REASSIGN_AFTER_INSTRUCTION)
from app.core.request_rules import RECLASSIFY_TYPES, my_turn, wrap_up_left
from app.core.schedule import due_at
from app.mock import consultation_video, store
from app.mock.records import Approval, Booking
from app.mock.request_actions import request_state


def classroom_of(card):
    state = store.state()
    if card.request_id:
        return state.requests[card.request_id].classroom_id
    if card.subject_type == "daily_note_batch":
        return state.note_inputs[card.subject_id].classroom_id
    owner_id = state.rules[card.subject_id].owner_id if card.subject_type == "memory_rule" else card.assignee_id
    return next(iter(store.classroom_ids_of(owner_id)), None)


def visible_to(user, card):
    return card.org_id == user.org_id and (user.role != "teacher" or card.assignee_id == user.id
            or (card.kind != "rule_proposal" and classroom_of(card) in store.classroom_ids_of(user.id)))


def in_scope(user, card_id):
    card = store.state().cards.get(card_id)
    if card is None or not visible_to(user, card):
        store.deny(user, req=store.state().requests.get(card.request_id) if card and card.org_id == user.org_id else None,
                   card=card if card and card.org_id == user.org_id else None)
    store.expire(card.request_id)
    return card


def close_reports(req):
    """DB 백엔드와 같이 요청이 끝날 때(예약 확정·반려) 열린 원장 보고 카드만 닫아요."""
    for report_card in store.cards_of(req.id):
        if report_card.kind == "director_report" and report_card.status not in ("done", "rejected"):
            touch(report_card, "done")


def version(card, value, approval=True):
    if card.status not in ("done", "rejected") and any(
            a.card_id == card.id and a.decision == "instruct" and a.card_version >= value for a in store.state().approvals):
        raise ApiError(409, "CARD_VERSION_CONFLICT", DIRECTOR_NOTE_FIRST, current_version=card.version,
                       director_instruction=True)
    if approval and any(a.card_id == card.id and a.card_version == value for a in store.state().approvals):
        raise ApiError(409, "ALREADY_DECIDED")
    if value != card.version:
        raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=card.version)


def touch(card, status=None):
    if status:
        card.status = status
    card.version += 1
    card.updated_at = store.now()
    card.closed_at = store.now() if card.status in ("done", "rejected") else None


def record(card, user, decision, reason_code=None, reason_text=None, edited_content=None):
    store.state().approvals.append(Approval(store.state().next_int(), card.id, card.org_id, card.version,
                                           user.id, decision, store.now(), reason_code, reason_text, edited_content))


def result(card, req, next_card=None):
    return {"card": {"id": card.id, "status": card.status, "version": card.version},
            "request": request_state(req) if req else None, "next_card_id": next_card.id if next_card else None}


def decide(user, card_id, body, background_tasks=None):
    with store._lock:
        card = in_scope(user, card_id)
        if (card.kind == "director_report" and user.role != "director") or not my_turn(user, card.assignee_id):
            raise ApiError(403, "FORBIDDEN_ROLE")
        version(card, body.version)
        req = store.state().requests.get(card.request_id)
        decision = body.decision
        consultation_report = (req and req.type == "consultation" and card.kind == "director_report"
                               and req.status != "escalated")
        # T04 3.2: 민원 회신의 승인·완료는 교사가 한다. 원장은 지시·재배정(API 설계 4.2).
        if (user.role == "director" and req and req.type == "complaint" and card.kind == "reply_draft"
                and card.assignee_id != user.id
                and decision in ("approve", "edit_approve", "complete")):
            raise ApiError(403, "FORBIDDEN_ROLE")
        valid = req is not None and req.status not in ("completed", "rejected")
        if consultation_report:
            valid = valid and ((decision in ("hold", "acknowledge") and card.status in ("pending", "in_review"))
                               or (decision in ("resume", "acknowledge") and card.status == "on_hold"))
        elif decision == "acknowledge":
            valid = False
        elif decision == "complete":
            valid = (valid and card.kind == "reply_draft" and card.status == "done"
                     and wrap_up_left(req.type, card.draft) and req.status == "sent_or_booked")
        elif decision == "resume":
            valid = valid and card.status == "on_hold" and req.status == "on_hold"
        else:
            valid = valid and card.status in ("pending", "in_review") and req.status == "awaiting_review"
        if card.kind == "director_report" and not consultation_report and decision not in ("hold", "resume"):
            valid = False
        if decision in ("approve", "edit_approve") and card.kind != "reply_draft":
            valid = False
        # 판단 필요는 재분류로 풀 수 있는 문의·민원만 막아요. 상담은 시간 확정 흐름 그대로예요.
        if (req and req.risk_level == "uncertain" and req.type in RECLASSIFY_TYPES
                and decision not in ("hold", "resume", "escalate")):
            valid = False
        if not valid:
            raise ApiError(409, "INVALID_TRANSITION")
        if decision == "complete" and req.parent_confirmed_at is None and not body.reason_text:
            raise ApiError(409, "REASON_REQUIRED")
        content = body.edited_content if decision == "edit_approve" else card.draft
        keep_evidence = None
        if decision == "edit_approve":
            if "evidence_chunk_ids" in content:
                keep_evidence = content["evidence_chunk_ids"]
                if not isinstance(keep_evidence, list) or not all(type(x) is int for x in keep_evidence):
                    raise ApiError(422, "VALIDATION_FAILED", "근거 목록 형식이 맞지 않아요.")
                existing = {e.chunk_id for e in store.state().evidence if e.card_id == card.id}
                if set(keep_evidence) - existing:
                    raise ApiError(422, "VALIDATION_FAILED", "이 카드의 근거 문서만 고를 수 있어요.")
                content = {k: v for k, v in content.items() if k != "evidence_chunk_ids"}
            if card.draft.get("note_evidence"):
                content = {**content, "note_evidence": card.draft["note_evidence"]}
            if (card.draft.get("partial") and "partial" not in content and isinstance(content.get("text"), str)
                    and content["text"].strip() == str(card.draft.get("text") or "").strip()):
                content = {**content, "partial": True}
        if decision in ("approve", "edit_approve") and not content.get("text", "").strip():
            raise ApiError(409, "INVALID_TRANSITION")
        if decision == "approve" and (card.check_result or {}).get("passed") is False:
            raise ApiError(409, "INVALID_TRANSITION")  # 검사 불합격 초안은 고친 글(edit_approve)만 나가요
        if keep_evidence is not None:
            keep_set = set(keep_evidence)
            state = store.state()
            orig_text = str(card.draft.get("text") or "")

            def _preserve(ev):
                if ev.card_id != card.id or ev.chunk_id in keep_set:
                    return True
                chunk = state.chunks.get(ev.chunk_id)
                doc = state.documents.get(chunk.document_id) if chunk else None
                if doc is None:
                    return False
                if doc.visibility not in ("parents", "all"):
                    return True
                if doc.doc_type == "law" and doc.source == "public_api":
                    first = doc.title.split(" ", 1)[0]
                    return not (first and first in orig_text)
                return False

            state.evidence = [e for e in state.evidence if _preserve(e)]
        record(card, user, decision, body.reason_code, body.reason_text, body.edited_content)
        if decision in ("reject", "dismiss"):
            from app.mock.memories import remember_rejection
            remember_rejection(user, card, decision, body.reason_code, body.reason_text)
        actor = {"card": card, "actor_type": "user", "actor_id": user.id}
        next_card = None
        if consultation_report:
            card.hold_until = body.hold_until if decision == "hold" else None
            touch(card, {"hold": "on_hold", "resume": "pending", "acknowledge": "done"}[decision])
            store.add_event(req, {"hold": "held", "resume": "resumed", "acknowledge": "report_acknowledged"}[decision],
                            reason_text=body.reason_text, **actor)
        elif decision in ("approve", "edit_approve"):
            from app.mock.memories import remember_answer
            remember_answer(user, card, req, content)
            card.draft = content
            card.status = "approved"
            store.set_request_status(req, "approved", action="approved", **actor)
            store.state().messages.append(store.Message(store.state().next_int(), req.id, "user", user.id, content["text"]))
            store.set_request_status(req, "sent_or_booked", action="sent", **actor)
            touch(card, "done")
        elif decision == "complete":
            store.set_request_status(req, "completed", action="completed", reason_text=body.reason_text, **actor)
            touch(card, "done")
        elif decision == "hold":
            card.hold_until = body.hold_until
            store.set_request_status(req, "on_hold", action="held", reason_text=body.reason_text, **actor)
            touch(card, "on_hold")
        elif decision == "resume":
            card.hold_until = None
            store.set_request_status(req, "awaiting_review", action="resumed", **actor)
            touch(card, "pending")
            store.expire(req.id)
        elif decision == "dismiss":
            for slot in store.slots_of_request(req.id):
                if slot.card_id == card.id and slot.status == "chosen_by_parent":
                    slot.status = "discarded"
            store.set_request_status(req, "rejected", action="dismissed", reason_code=body.reason_code,
                                     reason_text=body.reason_text, **actor)
            touch(card, "rejected")
            close_reports(req)
        elif decision == "escalate":
            next_card = report(req)
            store.set_request_status(req, "escalated", action="escalated", reason="manual", **actor)
            touch(card)
        elif decision == "reject":
            touch(card, "rejected")
            store.set_request_status(req, "assigned", action="rejected", reason_code=body.reason_code,
                                     reason_text=body.reason_text, **actor)
            next_card = store._new_card(req, card.kind, card.assignee_id, dict(card.draft))
            next_card.check_result = card.check_result
            if card.kind == "reply_draft":  # 거절 뒤 재초안은 초안 없는 카드(API 5.7). 담임이 직접 써서 edit_approve
                next_card.draft["text"] = ""
                next_card.check_result = None
            if card.kind == "consult_slots":
                for slot in store.slots_of_request(req.id):
                    slot.status = "discarded"
                store._propose_slots(next_card, next_card.assignee_id)
                store.set_request_status(req, "needs_info", action="info_requested", card=next_card)
            else:
                from app.mock.documents import attach_evidence
                attach_evidence(next_card)
                store.set_request_status(req, "awaiting_review", action="drafted", card=next_card)
        return result(card, req, next_card)


def report(req):
    existing = next((c for c in store.cards_of(req.id) if c.kind == "director_report"
                     and c.status not in ("done", "rejected")), None)
    return existing or store._new_card(req, "director_report", store.director_of(req.org_id),
                                      {"summary": req.body[:60]})


def reclassify(user, card_id, body):
    with store._lock:
        card = in_scope(user, card_id)
        if card.kind == "director_report" and user.role != "director":
            raise ApiError(403, "FORBIDDEN_ROLE")
        version(card, body.version, approval=False)
        req = store.state().requests.get(card.request_id)
        if req is None or req.type not in RECLASSIFY_TYPES or req.status not in ("awaiting_review", "escalated"):
            raise ApiError(409, "INVALID_TRANSITION")
        previous = req.risk_level
        req.risk_level, req.risk_category = body.risk_level, body.risk_category if body.risk_level == "urgent" else None
        for related in store.cards_of(req.id):
            related.due_at = due_at(req.created_at, req.type, req.risk_level, related.kind)
        reports = [c for c in store.cards_of(req.id) if c.kind == "director_report"
                   and c.status not in ("done", "rejected")]
        if previous != "urgent" and body.risk_level == "urgent":
            for reply in store.cards_of(req.id):
                if reply.kind == "reply_draft" and reply.status not in ("done", "rejected"):
                    reply.draft["text"] = ""
                    reply.check_result = None
                    if reply.id != card.id:
                        touch(reply)
        closed_target = False
        if user.role == "director" and body.risk_level == "normal":
            for report_card in reports:
                touch(report_card, "done")
                closed_target = closed_target or report_card.id == card.id
                if report_card.id != card.id:
                    store.add_event(req, "risk_reclassified", card=report_card, actor_type="user", actor_id=user.id,
                                    reason=body.reason, previous_risk_level=previous)
            reports = []
        if not closed_target:
            touch(card)
        store.set_request_status(req, "escalated" if reports else "awaiting_review", action="risk_reclassified", card=card,
                                 actor_type="user", actor_id=user.id, reason=body.reason, previous_risk_level=previous)
        if body.risk_level == "urgent":
            report_card = report(req)
            store.set_request_status(req, "escalated", action="escalated", card=report_card, actor_type="user", actor_id=user.id,
                                     reason="manual")
        from app.mock.card_views import staff_request
        return {"request": staff_request(req)}


def book(user, card_id, body, background_tasks=None):
    with store._lock:
        card = in_scope(user, card_id)
        if user.role != "teacher" or card.assignee_id != user.id:
            raise ApiError(403, "FORBIDDEN_ROLE")
        version(card, body.version)
        req = store.state().requests.get(card.request_id)
        slot = store.state().slots.get(body.slot_id)
        if slot is None or slot.card_id != card.id:
            store.deny(user)
        if card.kind != "consult_slots" or req.status == "escalated":
            raise ApiError(409, "INVALID_TRANSITION")
        if slot.status != "chosen_by_parent":
            raise ApiError(409, "SLOT_NOT_CHOSEN")
        if req.status != "awaiting_review" or card.status != "pending":
            raise ApiError(409, "INVALID_TRANSITION")
        if slot.period["start"] <= store.now():
            raise ApiError(409, "SLOT_PAST")
        mode = rules.booking_mode(body.mode, req.consult_mode)
        switched = mode == "in_person" and req.consult_mode == "video"
        if switched and store.room_taken(req.org_id, req.id, slot.room_id, slot.period):
            raise ApiError(409, "SLOT_TAKEN")
        if store.slot_conflicts(req.org_id, slot.teacher_id, slot.room_id, slot.period, mode) or any(
                b.status == "confirmed" and b.request_id == req.id for b in store.state().bookings.values()):
            if switched:
                raise ApiError(409, "SLOT_TAKEN")  # 보호자가 고른 시간은 화상으로 아직 쓸 수 있어요.
            slot.status = "discarded"
            round_no = max(s.round for s in store.slots_of_request(req.id) if s.card_id == card.id) + 1
            candidates = store._propose_slots(card, card.assignee_id, round_no)
            touch(card)
            store.set_request_status(req, "needs_info", action="slot_conflict_reproposed", card=card,
                                     actor_type="user", actor_id=user.id, slot_id=slot.id,
                                     new_slot_ids=[candidate.id for candidate in candidates])
            raise ApiError(409, "SLOT_TAKEN")
        record(card, user, "approve")
        booking = Booking(uuid4(), req.org_id, req.id, slot.id, slot.teacher_id, slot.room_id, dict(slot.period), user.id,
                          mode=mode, video_room=rules.new_room() if mode == "video" else None)
        store.state().bookings[booking.id] = booking
        for candidate in store.state().slots.values():
            if candidate.card_id == card.id:
                candidate.status = "confirmed" if candidate.id == slot.id else "discarded"
        store.set_request_status(req, "approved", action="approved", card=card, actor_type="user", actor_id=user.id)
        store.set_request_status(req, "sent_or_booked", action="booked", card=card, actor_type="user", actor_id=user.id)
        touch(card, "done")
        close_reports(req)
        return {"booking": consultation_video.confirmed(req.id), "request": request_state(req)}


def instruct(user, card_id, body):
    with store._lock:
        card = in_scope(user, card_id)
        version(card, body.version)
        req = store.state().requests.get(card.request_id)
        if req is None:
            raise ApiError(409, "INVALID_TRANSITION")
        if card.status in ("done", "rejected") or req.status in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION", NOTE_ON_CLOSED)
        if card.kind != "director_report" and req.status == "escalated" and any(
                c.kind == "director_report" and c.status not in ("done", "rejected") for c in store.cards_of(req.id)):
            raise ApiError(409, "INVALID_TRANSITION", NOTE_ON_REPORT)
        kind = "consult_slots" if req.type == "consultation" else "reply_draft"
        reply = next((c for c in reversed(store.cards_of(req.id)) if c.kind == kind
                      and c.status in ("pending", "in_review", "unassigned")), None)
        record(card, user, "instruct", reason_text=body.instruction)
        if (reply is None or card.kind != "director_report" or card.status not in ("pending", "in_review")
                or req.status != "escalated"):  # 말만 남겨요(DB와 같아요)
            touch(card)
            store.add_event(req, "instructed", card=card, actor_type="user", actor_id=user.id)
            return result(card, req)
        touch(card, "done")
        store.set_request_status(req, "awaiting_review", action="instructed", card=reply, actor_type="user", actor_id=user.id)
        response = result(card, req)
        if reply.assignee_id is None:
            response.update(next_action="reassign", message=REASSIGN_AFTER_INSTRUCTION)
        return response


def _move(card, req, target):
    """DB판 cards._move와 같아요. 보호자가 시간을 다시 골라야 하면 True예요."""
    card.assignee_id = target
    if card.status in ("done", "rejected"):
        return False
    if target is None and card.status in ("pending", "in_review"):
        card.status = "unassigned"
    elif target and card.status == "unassigned":
        card.status = "pending"
    touch(card)
    if not (target and req and card.kind == "consult_slots"
            and req.status not in ("sent_or_booked", "completed", "rejected") and store.confirmed_booking_of(req.id) is None):
        return False
    slots = [s for s in store.slots_of_request(req.id) if s.card_id == card.id
             and s.status in ("proposed", "chosen_by_parent")]
    discarded = [s for s in slots if store.slot_conflicts(
        card.org_id, target, s.room_id, s.period, store.consult_mode(card))]
    reset = any(s.status == "chosen_by_parent" for s in discarded)
    for slot in slots:
        if slot in discarded:
            slot.status = "discarded"
        else:
            slot.teacher_id = target
            if reset:
                slot.status, slot.chosen_at = "proposed", None
    round_no = max((s.round for s in store.slots_of_request(req.id) if s.card_id == card.id), default=0) + 1
    remaining = len(discarded) if slots else 3
    while remaining:
        candidates = store._propose_slots(card, target, round_no, count=min(remaining, 3))
        if not candidates:
            break
        remaining -= len(candidates)
        round_no += 1
    return reset or not slots


def _hand_over_booking(req, target):
    booking = store.confirmed_booking_of(req.id)
    if booking and booking.period["start"] > store.now() and not any(
            b.id != booking.id and b.status == "confirmed" and b.teacher_id == target
            and b.period["start"] < booking.period["end"] and booking.period["start"] < (b.expected_end_at or b.period["end"])
            for b in store.state().bookings.values()):
        booking.teacher_id = store.state().slots[booking.slot_id].teacher_id = target


def hand_over_class(user, classroom_id, *, previous=None, arrived=None):
    """DB판 cards.hand_over_class와 같은 뜻이에요."""
    target, state = store.homeroom_teacher(classroom_id), store.state()
    if not any(s.is_homeroom for s in state.classroom_staff if (s.classroom_id, s.user_id) == (classroom_id, target)):
        target = None
    if target == previous or arrived not in (None, target):
        return
    closed = ("completed", "rejected")
    mine = [c for c in state.cards.values() if c.kind not in ("director_report", "rule_proposal")
            and c.assignee_id == previous and c.org_id == user.org_id and classroom_of(c) == classroom_id]
    for card in mine:
        if card.request_id is None:
            _move(card, None, target)
    for req in [r for r in state.requests.values() if r.classroom_id == classroom_id]:
        cards = [c for c in mine if c.request_id == req.id]
        held = any(c.assignee_id for c in store.cards_of(req.id) if c.kind != "director_report")
        if not cards and (req.assignee_id != previous or (previous is None and held)):
            continue
        owned = req.assignee_id in (previous, None)
        for row in state.agent_reviews.values():
            if (row["source_id"], row["assignee_id"]) == (str(req.id), previous) and row["kind"] != "director_report":
                row.update(assignee_id=target, status={"pending": "unassigned", "unassigned": "pending"}.get(
                    row["status"], row["status"]) if None in (previous, target) else row["status"])
        if owned:
            req.assignee_id = target
        again = [c for c in cards if _move(c, req, target)]
        if target and req.type == "consultation":
            _hand_over_booking(req, target)
        if owned and req.status not in closed:
            card = next((c for c in cards if c.status not in ("done", "rejected")), cards[-1] if cards else None)
            todo = req.type in CARE_REQUEST_TYPES or card and (
                card.status not in ("done", "rejected") or req.type in ("complaint", "consultation"))
            store.add_event(req, "reassigned", card=card, actor_type="user", actor_id=user.id,
                            **{"from": previous, "to": target, "reason": CLASS_HANDOVER_REASON},
                            **({} if todo else {"record_only": True}))
        for card in again:
            store.set_request_status(req, "needs_info", action="info_requested", card=card)


def reassign(user, card_id, body):
    with store._lock:
        card = in_scope(user, card_id)
        target = store.get_user(body.assignee_id)
        if target is None or target.org_id != user.org_id or target.role != "teacher" or not target.is_active:
            store.deny(user)
        req = store.state().requests.get(card.request_id)
        left = card.status == "done" and card.assignee_id is None and req and req.status == "sent_or_booked"
        if card.kind == "director_report":
            raise ApiError(409, "INVALID_TRANSITION", "원장 보고 카드는 담당을 바꿀 수 없어요.")
        if card.kind == "rule_proposal":
            raise ApiError(409, "INVALID_TRANSITION", "규칙 제안 카드는 담당을 바꿀 수 없어요.")
        if card.status in ("done", "rejected") and not left:
            raise ApiError(409, "INVALID_TRANSITION", "이미 끝난 글은 담당을 바꿀 수 없어요.")
        previous = card.assignee_id
        if req:
            req.assignee_id = target.id
        reset = _move(card, req, target.id)
        if left:
            _hand_over_booking(req, target.id)
        store.add_event(req, "reassigned", card=card, actor_type="user", actor_id=user.id,
                        **{"from": previous, "to": target.id, "reason": body.reason})
        if reset:
            store.set_request_status(req, "needs_info", action="info_requested", card=card)
        return {"card": {"assignee": {"id": target.id, "display_name": target.display_name, "role": target.role},
                         "version": card.version}}


def rule_decision(user, rule_id, body):
    with store._lock:
        rule = store.state().rules.get(rule_id)
        if rule is None or rule.org_id != user.org_id or rule.owner_id != user.id:
            store.deny(user)
        if body.decision == "off":
            if rule.status != "active":
                raise ApiError(409, "INVALID_TRANSITION")
            rule.status, rule.decided_at = "off", store.now()
            return {"rule": {"id": rule.id, "status": rule.status}}
        if rule.status != "proposed":
            raise ApiError(409, "INVALID_TRANSITION")
        card = next((c for c in store.state().cards.values() if c.org_id == user.org_id
                     and c.subject_type == "memory_rule" and c.subject_id == rule.id and c.kind == "rule_proposal"), None)
        if card is None or card.status not in ("pending", "in_review"):
            raise ApiError(409, "INVALID_TRANSITION")
        rule.status = "active" if body.decision == "activate" else "declined"
        rule.decided_at = store.now()
        record(card, user, "approve" if body.decision == "activate" else "reject", reason_code=rule.reason_code)
        touch(card, "done")
        store.add_event(None, "approved" if body.decision == "activate" else "rejected", card=card,
                        actor_type="user", actor_id=user.id)
        return {"rule": {"id": rule.id, "status": rule.status}}


def stream(user, card_id):
    from app.api.streams import stream as replay
    card = in_scope(user, card_id)
    return replay(store.get_request(card.request_id), card)
