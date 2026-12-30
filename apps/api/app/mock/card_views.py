"""받은함 필터·상세·원장 현황."""

from collections import Counter
from datetime import timedelta

from agents.guardrails.injection import suspicious_chunk
from app.api.labels import note_batch_label, staff_label
from app.core.care import request_intent
from app.core.request_rules import done_first, finished_at, my_turn, wrap_up_left, inbox_row, inbox_select, inbox_summary, inbox_home, request_work, is_closed_request
from app.mock import cards, documents, notes, store
from app.mock.consultation_cancellation import is_cancelled

FILTERS = ("unassigned", "needs_review", "uncertain", "on_hold", "in_progress", "done")


def inbox_filter(card):
    req = store.state().requests.get(card.request_id)
    if (card.kind == "consult_slots" and card.status == "done" and card.assignee_id is None
            and req and req.status == "sent_or_booked"):
        return "unassigned"  # 상담을 잡은 뒤 담임이 빠졌어요(DB의 _bucket·overview와 같은 판정)
    # 회신 카드는 발송 뒤 done이어도 민원의 확인·처리 완료 차례를 계속 표시한다.
    waiting_completion = req and req.type == "complaint" and req.status == "sent_or_booked" and card.kind == "reply_draft" and card.status != "rejected"
    if (card.status in ("rejected", "done") and not waiting_completion) or (req and req.status in ("completed", "rejected")):
        return "done"
    if card.status == "on_hold" or (req and req.status == "on_hold"):
        return "on_hold" if card.assignee_id else "unassigned"  # DB의 _bucket·overview와 같은 판정
    if card.assignee_id is None:
        return "unassigned"
    if req and req.status == "escalated" and card.kind == "reply_draft":
        return "in_progress"
    if req and req.risk_level == "uncertain":
        return "uncertain"
    if (req and (req.status in ("awaiting_review", "escalated") or (waiting_completion and req.parent_confirmed_at))) or req is None:
        return "needs_review"
    return "in_progress"


def person(user_id):
    user = store.get_user(user_id)
    return {"id": user.id, "display_name": user.display_name, "role": user.role} if user else None


def requester_fields(req):
    child = store.state().children.get(req.child_id) if req else None
    requester = store.get_user(req.requester_id) if req else None
    return {"child_id": req.child_id if req else None,
            "child_name": child.display_name if child else None,
            "requester_name": requester.display_name if requester else None}


def staff_request(req, card_kind=None):
    from app.mock.request_actions import source_note
    return {k: getattr(req, k) for k in ("id", "type", "title", "body", "status", "risk_level", "risk_category",
                                        "parent_confirmed_at", "classroom_id", "created_at", "updated_at")} | {
        **requester_fields(req), **request_work(req.status), "intent": request_intent(req.type, req.intent),
        "source_note": source_note(req),
        "repeat_count": store.repeat_count(req), "missing_fields": req.missing_fields,
        "status_label": staff_label(req.status, req.type, card_kind=card_kind,
                                    consult_cancelled=is_cancelled(req)), "hold_until": store.hold_until_of(req.id)}


def item(card):
    req = store.state().requests.get(card.request_id)
    classroom = store.state().classrooms.get(cards.classroom_of(card))
    check = card.check_result
    note_batch = notes.batch_view(card.subject_id, card.org_id) if card.subject_type == "daily_note_batch" else None
    return {"id": card.id, "kind": card.kind, "status": card.status, "version": card.version,
            **requester_fields(req),
            "status_label": staff_label(req.status, req.type, card_kind=card.kind,
                                    consult_cancelled=is_cancelled(req)) if req else note_batch_label(card.status, note_batch["draft_status"], card.draft.get("validation_result"))
            if note_batch else "확인 필요" if card.status == "pending" else "완료",
            "note_batch": note_batch,
            "request_id": card.request_id, "request_type": req.type if req else None,
            "intent": request_intent(req.type, req.intent) if req else None,
            "title": req.title if req else card.draft.get("summary", ""), "urgency": req.urgency if req else None,
            "risk_level": req.risk_level if req else None,
            "risk_category": req.risk_category if req and req.risk_level == "urgent" else None,
            "is_urgent": bool(req and req.risk_level == "urgent"), "repeat_count": store.repeat_count(req) if req else None,
            "check": {"passed": check["passed"], "issue_count": len(check.get("issues", []))} if check else None,
            "parent_choice_count": sum(s.status == "chosen_by_parent" for s in store.state().slots.values()
                                       if s.card_id == card.id) if card.kind == "consult_slots" else None,
            "classroom": {"id": classroom.id, "name": classroom.name} if classroom else None, "assignee": person(card.assignee_id),
            "due_at": card.due_at, "is_delayed": bool(card.due_at and card.due_at < store.now()), "hold_until": card.hold_until,
            "received_at": card.created_at,
            "finished_at": finished_at(card.status, card.closed_at, req and req.status, req and req.closed_at)}


def finished_report(card):
    """지시를 마쳐 같은 글의 답장 카드가 이어받은 보고(DB의 without_finished_reports와 같아요)."""
    return card.kind == "director_report" and card.status == "done" and any(
        c.kind != "director_report" and c.status != "rejected" for c in store.cards_of(card.request_id))


def _after_booking(card, req):
    # 확정 상태의 정책은 DB를 읽지 않으므로 모의에서도 같은 함수를 그대로 쓴다.
    if not req or req.status != "sent_or_booked":
        return False
    from app.modules.cards.commands import after_booking
    return after_booking(None, vars(card), vars(req))


def listing(user, filter, request_type, risk_level, kind, assignee, page, size, *, queue=None):
    def bucket(card):  # 담당이 바뀐 글은 옛 담임에게 '대기 중'이에요(DB와 같은 판정)
        found = inbox_filter(card)
        req = store.state().requests.get(card.request_id)
        if (found == "done" and req and req.type == "inquiry" and req.status == "sent_or_booked"
                and card.kind == "reply_draft" and card.status == "done" and wrap_up_left(req.type, card.draft)):
            found = "needs_review"  # 나머지를 알려 드리기로 하고 보낸 문의(DB와 같은 판정)
        if found == "in_progress" and _after_booking(card, req):
            found = "needs_review"
        moved = card.kind != "director_report" and not my_turn(user, card.assignee_id)  # 긴급 보고는 담임 목록에 그대로
        return "in_progress" if moved and found in ("needs_review", "uncertain") else found

    with store._lock:
        store.expire()
        candidates = []
        for card in store.state().cards.values():
            if not cards.visible_to(user, card) or finished_report(card):
                continue
            row = item(card)
            if ((risk_level and row["risk_level"] != risk_level)
                    or (kind and card.kind != kind) or (assignee and card.assignee_id != user.id)):
                continue
            candidates.append(card)
        rows = [inbox_row(item(c), bucket(c)) for c in candidates]
        from app.mock import agent_reviews
        reviews = agent_reviews.listing(user, None, None, 1, 1_000_000)["items"] if user.role == "teacher" else []
        rows = inbox_home(rows, reviews, {str(r.id) for r in store.state().requests.values() if not is_closed_request(r.status)})
        type_selected = inbox_select(rows, filter=filter, queue=queue, now=store.now())
        type_counts = {key: sum(r["request_type"] == key for r in type_selected)
                       for key in ("complaint", "consultation", "inquiry")}
        type_counts["all"] = len(type_selected)
        if request_type and request_type != "all":
            rows = [r for r in rows if r["request_type"] == request_type]
        counts = Counter(r["inbox_filter"] for r in rows)
        selected = inbox_select(rows, filter=filter, queue=queue, now=store.now())
        selected.sort(key=lambda r: (not r["is_urgent"], r["due_at"] is None, r["due_at"] or store.now(), str(r["id"])))
        if filter == "done" or queue in ("done_today", "teacher_done"):
            selected = done_first(selected)
        return {"items": selected[(page-1)*size:page*size], "total": len(selected), "page": page,
                "size": size, "counts": {key: counts[key] for key in FILTERS}, "type_counts": type_counts,
                "summary": inbox_summary(rows, store.now())}


def consult_context(req):
    """DB판 card_views.consult_context와 같은 칸이에요."""
    from app.mock.consultation_cancellation import history
    if req is None:
        return {"cancellations": [], "parent_wish": None, "previous_request": None}
    consult = req.type == "consultation"
    wish = next((e for e in reversed(store.events_of(req.id)) if "preferred_times" in e.detail), None) if consult else None
    prev = store.state().requests.get(req.previous_request_id) if req.previous_request_id else None
    prev = prev if prev and prev.classroom_id == req.classroom_id else None
    return {
        "cancellations": history(req.id) if consult else [],
        "parent_wish": {"text": wish.detail["preferred_times"], "at": wish.created_at} if wish else None,
        "previous_request": {k: getattr(prev, k) for k in ("id", "type", "title", "body", "status", "created_at")}
        | {"cancellations": history(prev.id)} if prev else None,
    }


def detail(user, card_id):
    with store._lock:
        card = cards.in_scope(user, card_id)
        req = store.state().requests.get(card.request_id)
        evidence = documents.evidence(card)
        warnings = []
        if any(not e["is_current"] for e in evidence):
            warnings.append("stale_evidence")
        has_reply = card.kind == "reply_draft"
        if has_reply and ((not evidence and not card.draft.get("note_evidence")) or card.draft.get("no_evidence")):
            warnings.append("no_evidence")
        if card.draft.get("law_unchecked"):
            warnings.append("law_unchecked")
        if has_reply and card.check_result is None:
            warnings.append("check_unavailable")
        if card.draft.get("notify_failed"):
            warnings.append("notify_failed")
        if has_reply and req and any(m.sender_role == "parent" and suspicious_chunk(m.body) for m in store.messages_of(req.id)):
            warnings.append("partly_hidden")
        instructions = [a for a in store.state().approvals if a.decision == "instruct"
                        and store.state().cards[a.card_id].request_id == card.request_id] if req else []
        instruction = instructions[-1] if instructions else None
        escalations = [a for a in store.state().approvals if a.decision == "escalate"
                       and store.state().cards[a.card_id].request_id == card.request_id] if req else []
        escalation = escalations[-1] if escalations else None
        rule = store.state().rules.get(card.subject_id) if card.kind == "rule_proposal" else None
        note_batch = notes.batch_view(card.subject_id, card.org_id) if card.subject_type == "daily_note_batch" else None
        return {"card": {k: getattr(card, k) for k in ("id", "kind", "status", "version", "draft", "check_result", "check_attempts")}
                        | {"summary": card.draft.get("summary", ""), "note_batch": note_batch,
                           "after_booking": _after_booking(card, req),
                           "is_closed": card.status in ("done", "rejected") or bool(req and request_work(req.status)["is_closed"]),
                           "assignee": person(card.assignee_id), "my_turn": my_turn(user, card.assignee_id),
                           "status_label": note_batch_label(card.status, note_batch["draft_status"], card.draft.get("validation_result")) if note_batch else None},
                "request": staff_request(req, card.kind) if req else None,
                "evidence": evidence, "warnings": warnings,
                "messages": [{"id": m.id, "sender_type": m.sender_type, "sender_role": m.sender_role, "sender_label": m.sender_label(user.id),
                              "body": m.body, "created_at": m.created_at}
                             for m in store.messages_of(req.id)] if req else [],
                "parent_choices": [{"slot_id": s.id, "period": s.period, "room": store.state().rooms[s.room_id].name,
                                    "chosen_at": s.chosen_at, "hold_expires_at": s.chosen_at + timedelta(hours=24)}
                                   for s in store.state().slots.values() if s.card_id == card.id and s.status == "chosen_by_parent"],
                "requested_mode": req.consult_mode if req else None,
                **consult_context(req),
                "rule": {k: getattr(rule, k) for k in ("id", "reason_code", "rule_text", "status")} if rule else None,
                "director_instruction": {"text": instruction.reason_text, "by": person(instruction.decided_by),
                                         "at": instruction.created_at} if instruction else None,
                "escalation_note": {"text": escalation.reason_text, "by": person(escalation.decided_by),
                                    "at": escalation.created_at} if escalation and escalation.reason_text else None,
                "timeline": [e.__dict__ for e in store.state().events if (req and e.request_id == req.id) or e.card_id == card.id]}


def overview(user):
    with store._lock:
        store.expire()
        all_cards = [c for c in store.state().cards.values() if c.org_id == user.org_id]
        completed = {c.request_id for c in all_cards if c.status == "done" and c.closed_at
                     and c.closed_at >= store.now() - timedelta(days=30) and c.request_id}
        unconfirmed = [store.state().requests[rid] for rid in completed]
        summary = listing(user, None, None, None, None, None, 1, 1)["summary"]
        return {"summary": summary, "unassigned": summary["unassigned"], "waiting": summary["waiting"],
                "delayed": summary["delayed"],
                "done_today": summary["done_today"],
                "completed_unconfirmed": sum(r.type == "complaint" and r.status == "completed" and r.parent_confirmed_at is None for r in unconfirmed),
                "reassignments": [{"card_id": e.card_id, **e.detail, "at": e.created_at} for e in store.state().events
                                  if e.org_id == user.org_id and e.action == "reassigned"
                                  and e.card_id and e.detail["to"]], "eval": []}
