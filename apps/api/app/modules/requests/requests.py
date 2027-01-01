"""학부모 요청·대화·확인. 범위 검사와 SQL 변경을 같은 트랜잭션에서 해요."""

from contextlib import nullcontext
from datetime import datetime
from typing import get_args

from sqlalchemy import text

from app.modules.consultations import bookings, slot_audit
from app.api.labels import CONSULT_REPLIED, notice_kinds, parent_label, resolution, staff_label, timeline_stage
from app.api.schemas.requests import RequestType
from app.core import config, scope
from app.core.constants import CARE_REQUEST_TYPES, CONSULTATION_WINDOW_DAYS, MEDICATION_FIELDS
from app.core.care import request_intent, together
from app.core.db import transaction
from app.core.schedule import KST
from app.core.errors import ApiError
from app.core.consents import require_complete
from app.core.jobs import dispatch
from app.core.request_rules import RECLASSIFY_TYPES, waiting_state, request_work
from app.modules.cards import commands as card_commands
from app.modules.consultations import cancellation, commands as schedule
from app.modules.requests import care, commands, ports, supervisor
from app.modules.requests.commands import set_status
from app.modules.requests.events import record


def _lock(connection, request_id):
    return dict(connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                   {"id": request_id}).mappings().one())


def mixed_items(kind, body, proposal):
    """아직 나누지 않은 보호자 글에 섞인 업무를 순서대로 나눈다. 대상과 권한은 접수에서 가져온다.

    글이 여럿이면 항목마다 한 글 안에 둔다. 두 글에 걸치면 투약·귀가나 상담을 후속 요청으로 옮기지 못한다(followup_body).

    인사말·이음말이 인용에서 빠져도 이웃한 업무에 붙여 원문을 잃지 않는다. 긴급은 글 전체를 한 항목으로 먼저 보고하고
    함께 적은 다른 업무는 담임이 이어서 볼 항목으로 남긴다. 고른 종류의 업무가 글에 없어도 접수 종류는 바꾸지 않고,
    글에 있는 업무만 남긴다. by_hand는 AI를 부르지 않고 담임에게 맡기는 까닭이다.
    권한 밖 부탁은 그 항목만 막고 나머지 업무는 그대로 둔다. 어느 말인지 원문에서 찾지 못하면 글 전체를 초안 없이 담임에게 맡긴다.
    """
    whole = supervisor.validate_proposal(kind, body, proposal)
    parts = proposal.get("items")
    parts = parts if isinstance(parts, list) else []
    parts = supervisor.message_items(body, parts)
    supervisor.carry_risk_reason(kind, whole, proposal, parts)
    urgent = whole["urgency"] == "urgent" or supervisor.needs_harm_report(kind, body, proposal) or any(
        isinstance(p, dict) and "urgent" in (p.get("risk_level"), p.get("urgency")) for p in [proposal, *parts])
    if urgent:
        whole["urgency"] = "urgent"
    masked, first = supervisor.safe_body(body), getattr(body, "unread", getattr(body, "latest_start", 0))
    refused = kind not in CARE_REQUEST_TYPES and any(map(supervisor.denied, parts))
    unplaced = ([(kind, (first, len(body)), dict(whole, by_hand="unplaced", intent="ask"))]
                if refused and not urgent and not whole["out_of_scope_kind"] else [])
    for p in parts:
        if not isinstance(p, dict) or p.get("work_type") not in get_args(RequestType):
            return whole, unplaced
        quote = p.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            return whole, unplaced
    # AI가 건너뛴 글이 있거나 어느 글의 인용인지 모르면 나눈 것으로 보지 않는다.
    quotes, unread, added = [p["quote"] for p in parts], getattr(body, "unread", 0), bool(first)
    found = supervisor.placed(masked, supervisor.parent_spans(body, first), quotes)
    kept, divided = getattr(body, "kept", ()), getattr(body, "divided", 0)
    if not found and (kept or divided):
        remaining = []
        for a, b in supervisor.parent_spans(body, body.settled if divided else first):
            covered = all(masked[i].isspace() or any(left <= i < right for _, left, right in kept)
                          for i in range(a, b))
            if not covered:  # 일부만 맡은 글까지 빼면 아직 맡지 않은 상담이 사라진다
                remaining.append((a, b))
        found = supervisor.placed(masked, remaining, quotes)
        if found:
            first, added = remaining[0][0], bool(remaining[0][0])
    if not found and unplaced and unread < first:  # 상담 접수는 AI가 대화를 다시 읽는다. 거절할 말이 앞 글에 있는지도 본다
        found, first = supervisor.placed(masked, supervisor.parent_spans(body, unread), quotes), unread
    fallback = None
    if not found and kept and kind == "consultation":
        fresh = supervisor.placed(masked, supervisor.parent_spans(body, body.latest_start), quotes)
        if fresh and not urgent and any(p["work_type"] == "inquiry" for p in parts):
            found, first = fresh, body.latest_start
            fallback = (getattr(body, "answered", 0), len(body))
    if not found:
        return whole, unplaced
    items, begin = [], first
    for i, (p, (start, span)) in enumerate(zip(parts, found, strict=True)):
        job, quote = p["work_type"], p["quote"]
        shared = i + 1 < len(parts) and found[i + 1][1] == span
        begin, end = max(begin, span[0]), start + len(quote) if shared else len(masked[:span[1]].rstrip())
        begin += len(masked[begin:end]) - len(masked[begin:end].lstrip())
        if shared and supervisor.keeps_rest(job, supervisor.validate_proposal(job, "", p), parts[i + 1]):
            end = len(masked[:found[i + 1][0]].rstrip())
        fields = supervisor.validate_proposal(job, body[begin:end], p)
        supervisor.one_question(fields, masked[begin:end], [p])
        if "urgent" in (fields["urgency"], p.get("risk_level"), p.get("urgency")):
            fields["urgency"] = whole["urgency"] = "urgent"
            urgent = True
        if not urgent and whole.get("risk_level") == "uncertain" and not fields["out_of_scope_kind"]:
            fields["risk_level"] = "uncertain"
            fields.setdefault("risk_reason", whole.get("risk_reason"))
        if job in CARE_REQUEST_TYPES:
            from app.modules.requests.care_read import quoted_values
            keys = ("pickup_relation", "pickup_time") if job == "pickup" else MEDICATION_FIELDS
            values = quoted_values(quote, p, keys)
            # 이력에는 글이나 약 이름 대신 검증한 인용 위치만 남긴다.
            fields["care_spans"] = [(start - begin + i, start - begin + i + len(v))
                                    for v in values.values() if (i := quote.find(v)) >= 0]
        items.append((job, (begin, end), fields))
        begin = end
    supervisor.drop_old_fee(kind, whole,
                            [fields for _, (start, end), fields in items if end > first], body)
    whole, items = supervisor.route_fees(kind, whole, items)
    if fallback is not None:
        return whole, [(kind, fallback, whole), *(piece for piece in items if piece[0] != kind)]
    jobs = {job for job, _, _ in items}
    if whole.get("by_hand") == "fee" and not any(fields.get("by_hand") == "fee" for _, _, fields in items):
        # 전체에만 payment가 있으면 문의·민원은 통째로 원장에게 보내되 케어·상담은 보존한다.
        preserved = [(job, span, fields) for job, span, fields in items
                     if job in ("medication", "pickup", "consultation")]
        return whole, [(kind, (first, len(body)), whole), *preserved]
    if whole.get("fee_report"):
        items = [(job, span, {**fields, "fee_report": True} if job == "consultation" else fields)
                 for job, span, fields in items]
    blocked = [fields for _, _, fields in items if supervisor.denied(fields)]
    if refused and not urgent and len(blocked) == len(items) and (kind not in jobs or len(items) == 1):
        # 글 전체가 권한 밖이면 접수를 한 건으로 막는다. 전체 칸만 빠졌으면 항목의 까닭을 쓰되 다른 집 정보를 앞세운다.
        if whole["out_of_scope_kind"]:
            return whole, []
        stop = next((f for f in blocked if f["out_of_scope_kind"] in ("others_privacy", "other_family")), blocked[0])
        return whole, [(kind, (first, len(body)), dict(whole, intent="ask", out_of_scope_kind=stop["out_of_scope_kind"],
                                                       risk_level=stop.get("risk_level", "normal")))]
    if jobs <= {kind}:
        fee_item = (whole.get("by_hand") == "fee" or whole.get("fee_report")
                    or any(fields.get("by_hand") == "fee" or fields.get("fee_report") for _, _, fields in items))
        # 원문에서 찾은 상담이 둘이면 하나로 합치지 않는다. 합치면 둘째 상담이 담임에게 보이지 않는다.
        # 다른 담당 업무로 넘기라는 기존 분류는 dispatch의 handoff 검증 경로가 맡아요.
        validated_consultation = kind == "consultation" and (bool(kept) or len(items) > 1) and not proposal.get("handoff")
        if fee_item or validated_consultation:
            return whole, items or [(kind, (first, len(body)), whole)]
        return whole, []
    if urgent:
        # 원장은 글 전체를 첫 항목으로 한 번만 보고받는다. 한 항목에서만 드러난 위험도 그 보고에 올린다.
        # 권한 밖 요청은 안내를 보내지 않고 그 보고에서 사람이 본다.
        danger = next((c for p in parts if p.get("risk_level") == "urgent"
                       and isinstance(c := p.get("risk_category"), str) and c in supervisor.RISK_CATEGORIES), None)
        if danger and whole.get("risk_level", "urgent") != "urgent":
            whole.update(risk_level="urgent", risk_category=danger, out_of_scope_kind=None)
        others = [(job, span, dict(fields, by_hand="urgent", intent="ask"))
                  for job, span, fields in items if job != kind and not fields["out_of_scope_kind"]]
        return whole, [(kind, (0, len(body)), whole), *others] if others else []
    if whole["out_of_scope_kind"] and not any(f["out_of_scope_kind"] for _, _, f in items):
        return whole, []
    if kind not in jobs:
        whole["intent"] = "ask"
        clear = dict(whole, out_of_scope_kind=None) if blocked else whole  # 권한 밖 표시는 그 항목이 가진다
        # 선택한 종류는 접수에 보존한다. 실제 돌봄 양식과 원장 담당은 기존 처리 경로를 지킨다.
        answer_items = [(job, span, fields) for job, span, fields in items
                        if kind in RECLASSIFY_TYPES and job in RECLASSIFY_TYPES and not supervisor.denied(fields)]
        runs = [[]]
        for piece in items:  # 사이에 권한 밖 부탁이 끼면 답장 글을 거기서 나눈다
            if supervisor.denied(piece[2]):
                runs.append([])
            elif piece in answer_items:
                runs[-1].append(piece[1])
        answers = [(run[0][0], run[-1][1]) for run in runs if run]
        fee_answer = bool(answers) and any(fields.get("by_hand") == "fee" for _, _, fields in answer_items)
        if kind not in CARE_REQUEST_TYPES and not any(f.get("by_hand") == "fee" for _, _, f in items):
            if answers:
                # 문의와 민원은 같은 회신 카드다. 중복 검토안을 만들지 않고 접수 권한으로 한 번만 쓴다.
                other = [piece for piece in items if piece not in answer_items]
                return whole, [*other, *((kind, span, clear) for span in answers)]
            if kind != "consultation" or not added:
                # 후속 업무만 있는 접수는 review_pending이 검토 대기로 옮긴다.
                return whole, items
            # 상담은 새 글이 오면 앞서 만든 시간 카드를 닫고 이어 받지 않는다. 인사만 이어 써도 부탁한 상담이 사라지지 않게 담임에게 남긴다.
        items = [(job, span, dict(f, by_hand="answered") if (job, span, f) in answer_items else f)
                 for job, span, f in items]
        span = (answers[0][0], answers[-1][1]) if answers else (first, len(body))
        own = clear if answers or kind in CARE_REQUEST_TYPES else dict(clear, by_hand="mismatch")
        if fee_answer:
            own = {**own, "by_hand": "fee", "out_of_scope_kind": None, "intent": "ask"}
        return whole, [*items, (kind, span, own)]
    primary = [f for job, _, f in items if job == kind]
    whole["intent"] = "ask" if any(f["intent"] == "ask" for f in primary) else "notice"
    return whole, items


def create(user, *, background_tasks, client_request_id, type, body, child_id, previous_request_id, trace_id,
           pickup_guardian_id=None, source_note_id=None, consult_mode=None, enqueue_pickup=True, **care_fields):
    design = config.settings.agent_design
    with transaction() as connection:
        req, created = commands.intake(
            connection, user, design=design, client_request_id=client_request_id, type=type, body=body,
            child_id=child_id, previous_request_id=previous_request_id, trace_id=trace_id,
            pickup_guardian_id=pickup_guardian_id, source_note_id=source_note_id, consult_mode=consult_mode,
            **care_fields)
    if not created:
        return req, False
    if design != "a":
        if req["type"] not in CARE_REQUEST_TYPES:
            dispatch("request", req["id"], background_tasks)
        else:
            from app.modules.requests import care_read
            if care_read.empty_fields(req["type"], req["care_detail"]):  # 글로만 적은 요청은 AI가 읽어 빈 칸을 채워요(응답은 기다리지 않아요)
                with transaction() as connection:
                    days = commands.day_group(connection, req)
                for row in days:
                    background_tasks.add_task(care_read.read_care, row["id"])
    if enqueue_pickup and req["type"] == "pickup":
        from app.modules.requests import pickup_notice
        with transaction() as connection:
            ids = [r["id"] for r in commands.day_group(connection, req)]
        pickup_notice.enqueue(background_tasks, ids, mode="db")
    return req, True


# 보류가 끝났거나 학부모가 고른 상담 후보가 24시간 넘게 확정되지 않은 카드. 목록은 이 조건으로 한 번에 골라요.
EXPIRE_DUE = """((c.status='on_hold' AND c.hold_until<=CURRENT_DATE) OR EXISTS (
            SELECT 1 FROM consultation_slots s WHERE s.card_id=c.id AND s.status='chosen_by_parent'
              AND s.chosen_at<=now()-interval '24 hours'
              AND EXISTS (SELECT 1 FROM requests r WHERE r.id=c.request_id AND r.status='awaiting_review')))"""


def _expire_due(connection, org_id, request_ids):
    if not request_ids:
        return set()
    return set(connection.scalars(text(f"""
        SELECT DISTINCT c.request_id FROM cards c
        WHERE c.org_id=:org AND c.request_id=ANY(CAST(:ids AS uuid[])) AND {EXPIRE_DUE}
    """), {"org": org_id, "ids": [str(i) for i in request_ids]}))


def _expire_superseded_reply(connection, req, card):
    """보류 기한은 지키되, 새 글의 카드가 그 질문을 맡았거나 맡을 회신과 검토는 다시 열지 않는다."""
    from app.modules.cards.cards import touch
    from app.modules.orchestration import store

    if store.started_design(connection, "request", req["id"]) != "a":
        return False
    first, latest = connection.execute(text("""
        SELECT min(id),max(id) FROM request_messages
        WHERE org_id=:org_id AND request_id=:id AND sender_id=:requester_id AND sender_type='user'
    """), req).one()
    # 카드 결정과 같이, 후속 접수에 연결한 원 배정은 후속 접수의 첫 글에 해당한다.
    # 새 글을 아직 나누지 않았으면 닫아 둔다. 닫힌 질문은 새 판이 이어 받는다(entry._request).
    if first == latest or not connection.scalar(text("""
        SELECT :hold_until<=CURRENT_DATE AND EXISTS (SELECT FROM agent_reviews WHERE org_id=:org_id AND card_id=:id) AND (
            NOT EXISTS (SELECT FROM agent_reviews WHERE org_id=:org_id AND incident_id=:request_id AND input_version=:latest)
            OR EXISTS (
                SELECT FROM agent_reviews r JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
                JOIN agent_dispatch x ON (x.org_id,x.incident_id,x.work_type)=(d.org_id,:request_id,d.work_type) AND x.seq IS NOT NULL
                  AND (d.followup_request_id=:request_id OR x.input_version>d.input_version
                       AND x.evidence_start<=d.evidence_start AND x.evidence_end>=d.evidence_end)
                JOIN agent_reviews y ON (y.org_id,y.dispatch_id)=(x.org_id,x.id) AND y.card_id<>r.card_id
                WHERE r.org_id=:org_id AND r.card_id=:id)
            OR EXISTS (  -- 상담은 새 판이 이어 받지 않고 새 글로 다시 정한다. 새 글이 있으면 옛 카드는 닫는다
                SELECT FROM agent_reviews r JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
                WHERE r.org_id=:org_id AND r.card_id=:id AND d.work_type NOT IN ('inquiry','complaint')
                  AND (d.followup_request_id=:request_id OR r.input_version<:latest)))
    """), dict(card, latest=latest)):
        return False
    touch(connection, dict(card, hold_until=None), "rejected")
    if req["status"] == "on_hold":
        current = connection.execute(text("""
            SELECT c.* FROM cards c JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id)
            WHERE c.org_id=:org_id AND c.request_id=:id AND c.kind='reply_draft'
              AND c.status IN ('pending','in_review','unassigned') AND r.input_version=:latest
            ORDER BY c.id LIMIT 1
        """), dict(req, latest=latest)).mappings().first()
        set_status(connection, req, "awaiting_review", action="resumed", card=current, automatic=True)
    return True


def _expire(connection, req):
    expired = connection.scalar(text(f"""
        SELECT EXISTS (SELECT 1 FROM cards c WHERE c.request_id=:id AND {EXPIRE_DUE})
    """), {"id": req["id"]})
    if not expired:
        return req
    req = _lock(connection, req["id"])
    cards = connection.execute(text("SELECT * FROM cards WHERE request_id=:id ORDER BY id FOR NO KEY UPDATE"),
                               {"id": req["id"]}).mappings().all()
    for row in cards:
        card = dict(row)
        if (card["status"] == "on_hold" and card["kind"] == "reply_draft"
                and _expire_superseded_reply(connection, req, card)):
            continue
        if card["status"] == "on_hold" and (resumed := card_commands.resume_expired_hold(connection, card)):
            card = resumed
            if card["kind"] == "director_report" and req["type"] == "consultation":
                record(connection, req, "resumed", card=card, automatic=True)
            else:
                commands.resume(connection, req, card=card, automatic=True)
        if req["status"] != "awaiting_review":
            continue
        if schedule.reset_expired(connection, req["org_id"], card["id"]):
            commands.slot_hold_expired(connection, req, card)
    return req


def _hold_until(connection, req):
    return _hold_untils(connection, [req]).get(req["id"])


def _hold_untils(connection, requests):
    """보류한 요청마다 다시 볼 날. 목록은 요청 수만큼 묻지 않고 한 번에 읽어요."""
    if not requests:
        return {}
    return dict(connection.execute(text("""
        SELECT DISTINCT ON (c.request_id) c.request_id,c.hold_until
        FROM cards c JOIN requests r ON (r.id,r.org_id)=(c.request_id,c.org_id)
        WHERE c.org_id=:org AND c.request_id=ANY(CAST(:ids AS uuid[])) AND c.status='on_hold'
          AND (c.kind<>'director_report' OR r.type<>'consultation')
        ORDER BY c.request_id,c.created_at,c.id
    """), {"org": requests[0]["org_id"], "ids": [str(r["id"]) for r in requests]}).all())


def sweep_expired_requests():
    """조회가 없어도 보류 예정일·상담 체크 만료를 같은 상태 전이로 처리해요."""
    with transaction() as connection:
        if not connection.scalar(text(
            "SELECT pg_try_advisory_xact_lock(hashtextextended('requests:expiry',0))"
        )):
            return 0
        rows = connection.execute(text("""
            SELECT r.* FROM requests r WHERE EXISTS (
                SELECT 1 FROM cards c WHERE c.request_id=r.id AND (
                    (c.status='on_hold' AND c.hold_until<=CURRENT_DATE) OR
                    (r.status='awaiting_review' AND EXISTS (
                        SELECT 1 FROM consultation_slots s WHERE s.card_id=c.id
                          AND s.status='chosen_by_parent' AND s.chosen_at<=now()-interval '24 hours'))))
            ORDER BY r.id FOR NO KEY UPDATE OF r SKIP LOCKED
        """)).mappings().all()
        for row in rows:
            _expire(connection, dict(row))
        return len(rows)


def _slot_candidates(connection, req, teacher, now, preference, count=3):
    """희망 해석은 잠금 전 한 번만 하고 교사·방·시간은 저장 직전에 조회한다."""
    from datetime import timedelta
    from app.modules.consultations import slots
    from app.modules.memories.memories import load_preferences

    from agents.graphs.role_tools import beyond_window

    if (not teacher or (preference or {}).get("invalid_date")
            or all(beyond_window(one, now.date()) for one in slots.wishes_of(preference))):
        return []
    org = req["org_id"]
    rules = slots.slot_rules(connection, org, teacher)
    explicit = preference or {}
    ranking = slots.preferred_or_memory(explicit, load_preferences(connection, org, req["requester_id"]))
    if explicit.get("outside_hours"):
        from app.modules.documents.ports import closed_spans

        ranking = slots.near_wish(explicit, now.date(), closed_spans(connection, org, unconfirmed=True))
    candidates = []
    for offset in range(1, CONSULTATION_WINDOW_DAYS + 1):
        day = now.date() + timedelta(days=offset)

        candidates.extend(slots.find_consult_slots(connection, teacher, day, org_id=org, request_id=req["id"],
                                                    now=now, rules=rules, preference=ranking,
                                                    mode=req.get("consult_mode")))
        if len(candidates) >= count and not ranking:
            break
    ranked = sorted(candidates, key=slots.preference_key(ranking, now))[:count]
    return slot_audit.Candidates((dict(row, teacher_id=teacher) for row in ranked), explicit, ranking)


def reoffer_candidates(connection, req, card, dispatch_ids, now, preference, *, ask_teacher=False):
    """A의 새 후보를 찾고, 희망 시간을 묻는 카드를 만들거나 닫아요. 카드를 잠그니 시간 후보를 잠그기 전에 불러요.
    선생님께 여쭤보면(ask_teacher) 후보 대신 담임이 답할 카드를 만들어요."""
    from agents.graphs.role_tools import beyond_window, outside_reply, slot_question
    from app.modules.cards import commands as cards
    from app.modules.cards.cards import touch
    from app.modules.orchestration.interfaces import CardDraft

    if len(dispatch_ids) != 1:
        raise ApiError(409, "INVALID_TRANSITION")
    org, key = req["org_id"], dispatch_ids[0]
    outside = bool((preference or {}).get("outside_hours"))
    candidates = [] if ask_teacher else _slot_candidates(connection, req, card["assignee_id"], now, preference)
    ask_teacher = ask_teacher or outside and not candidates
    question = None if ask_teacher else slot_question(candidates, beyond=beyond_window(preference, now.date()), unclear=bool(preference.get("invalid_date")))
    if question:
        cards.save_review(connection, org, key, CardDraft("needs_info", "consultation", {"text": question}))
    else:
        for review in cards.reviews(connection, org, key):
            if review["kind"] == "needs_info" and review["purpose"] == "consultation" and review["card_id"]:
                old = cards.get_card(connection, org, review["card_id"], lock=True)
                if old["status"] in ("pending", "in_review", "unassigned"):
                    touch(connection, old, "rejected")
    if ask_teacher:
        cards.save_review(connection, org, key, outside_reply(preference, req["consult_mode"]))
        set_status(connection, req, "awaiting_review", action="returned", actor_type="user", actor_id=req["requester_id"])
    return candidates


def reoffer(connection, req, card, candidates, *, preference, round_no):
    """옛 후보를 버리고 새 후보를 내요. candidates는 A에서 미리 찾은 후보이고, None이면 여기서 찾아요."""
    from app.modules.consultations import slots as timetable

    org = req["org_id"]
    if candidates is None:
        schedule.discard_slots(connection, org, card["id"])
        return timetable.propose_slots(connection, req, card, card["assignee_id"], round_no, explicit=preference)
    return [dict(id=value, status="proposed") for value in schedule.repropose_slots(connection, org, card["id"], candidates)]


def choices(user, request_id, body):
    from app.modules.consultations import slots as timetable
    from app.modules.consultations.bookings import lock_resources
    from app.modules.documents.ports import closed_spans
    from app.modules.orchestration import store

    candidates = preference = None
    now = datetime.now(KST)
    if body.none_fit:
        # 희망 해석은 DB 연결을 돌려준 뒤에 한 번만 하고, 아래에서 잠근 뒤 요청 상태를 다시 봐요.
        with transaction() as connection:
            initial = scope.request_in_scope(user, request_id, connection=connection)
            # legacy는 고른 시간이 만료된 요청도 아래에서 다시 열어요.
            ready = ("needs_info",) if store.started_design(connection, "request", request_id) == "a" else (
                "needs_info", "awaiting_review")
            if initial["type"] != "consultation" or initial["status"] not in ready:
                raise ApiError(409, "INVALID_TRANSITION")
            wanted = timetable.nameless(connection, initial, body.preferred_times)
            known = slot_audit.last_wish(connection, user.org_id, request_id, now.date())
            closed = closed_spans(connection, user.org_id, unconfirmed=True)
            first_wish = timetable.nameless(connection, initial, initial.get("body"))
        first = known if known is not None else timetable.read_preference(first_wish, now, closed=closed, written_on=initial.get("created_at"))
        continued = timetable.continue_preference(first, timetable.read_preference(wanted, now, closed=closed, previous=first)) if wanted else first
        preference = timetable.settle_wish(continued, now.date(), closed) or {}
    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        is_a = store.started_design(connection, "request", request_id) == "a"
        repropose = is_a and body.none_fit
        req = _lock(connection, request_id)
        if body.ask_teacher and not is_a:
            raise ApiError(409, "INVALID_TRANSITION")
        if repropose:
            # 만료 처리도 카드를 잠그므로 먼저 재개 가능한 상담까지 배정 ID 순으로 잠근다.
            links = connection.execute(text("""
                SELECT c.id, r.dispatch_id FROM cards c JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id)
                WHERE c.org_id=:org AND c.request_id=:id AND c.kind='consult_slots' AND r.kind='consult_slots'
                  AND c.status IN ('pending','in_review','unassigned','on_hold') ORDER BY r.dispatch_id
            """), dict(org=user.org_id, id=request_id)).all()
            for link in links:
                store.get_dispatch(connection, user.org_id, link.dispatch_id, lock=True)
        req = _expire(connection, req)
        if req["type"] != "consultation" or req["status"] != "needs_info":
            raise ApiError(409, "INVALID_TRANSITION")
        card = connection.execute(text("""
            SELECT * FROM cards WHERE request_id=:id AND kind='consult_slots'
              AND status IN ('pending','in_review','unassigned') ORDER BY created_at DESC,id DESC
            LIMIT 1 FOR NO KEY UPDATE
        """), {"id": request_id}).mappings().one_or_none()
        if card is None:
            raise ApiError(409, "INVALID_TRANSITION")
        # 접수 잠금 안에서 같은 카드의 직전 희망을 대조해 동시 재전송도 한 번만 반영한다.
        repeat = repropose and not body.ask_teacher and body.preferred_times == connection.scalar(text("""
            SELECT detail->>'preferred_times' FROM events
            WHERE request_id=:id AND card_id=:card ORDER BY id DESC LIMIT 1
        """), dict(id=request_id, card=card["id"]))
        if repropose and not repeat:
            keys = [link.dispatch_id for link in links if link.id == card["id"]]
            # 상담 시간 밖의 때를 또 바라면 날짜만 바꾼 후보를 되풀이하지 않고 선생님께 넘겨요.
            again = preference.get("outside_hours") and slot_audit.offered_outside(connection, user.org_id, request_id)
            candidates = reoffer_candidates(connection, req, card, keys, now, preference,
                                            ask_teacher=body.ask_teacher or bool(again))
        current_round = connection.scalar(text("SELECT coalesce(max(round),0) FROM consultation_slots WHERE card_id=:id"),
                                          {"id": card["id"]})
        slots = connection.execute(text("""
            SELECT * FROM consultation_slots WHERE card_id=:id AND status IN ('proposed','chosen_by_parent')
            ORDER BY round,rank FOR NO KEY UPDATE
        """), {"id": card["id"]}).mappings().all()
        if repeat:
            slots = [dict(id=row["id"], status=row["status"]) for row in slots]
        elif body.none_fit:
            slots = reoffer(connection, req, card, candidates, preference=preference,
                            round_no=current_round + 1)
            if body.preferred_times:
                record(connection, req, "info_requested", card=card, actor_type="user", actor_id=user.id,
                       preferred_times=body.preferred_times, wish=preference)
        else:
            selected = [row for row in slots if row["id"] in body.slot_ids]
            if len(selected) != len(body.slot_ids):
                scope._checked(user, None, False, "slot", body.slot_ids)
            lock_resources(connection, selected)
            for row in selected:
                if connection.scalar(text("SELECT :start<=clock_timestamp()"), {"start": row["period"].lower}):
                    raise ApiError(409, "SLOT_PAST")
                from app.modules.consultations import slots as timetable
                taken = not timetable.still_available(connection, dict(card, assignee_id=card["assignee_id"] or row["teacher_id"]),
                    dict(start=row["period"].lower, end=row["period"].upper, room_id=row["room_id"]),
                    timetable.slot_rules(connection, user.org_id, row["teacher_id"]), mode=req["consult_mode"])
                if taken:
                    raise ApiError(409, "SLOT_TAKEN")
            if is_a:
                schedule.choose_slots(connection, user.org_id, card["id"], body.slot_ids, user.id)
                slots = [dict(id=row["id"], status="chosen_by_parent") for row in selected]
            else:
                slots = schedule.mark_legacy_chosen(connection, card["id"], selected)
            commands.slots_chosen(connection, req, card, user.id)
        return {"slots": [dict(row) for row in slots], "request": {
            key: req[key] for key in ("id", "status", "parent_confirmed_at")}}


def source_note(connection, req):
    if req["source_note_id"] is None:
        return None
    row = connection.execute(text("SELECT id AS note_id,note_date FROM daily_notes WHERE id=:id AND org_id=:org"),
                             {"id": req["source_note_id"], "org": req["org_id"]}).mappings().one_or_none()
    return dict(row) if row else None


def _consult_questions(connection, org_id, requests):
    """학부모 답을 기다리지만 고를 시간은 없는 상담이에요. 다른 날짜 등을 되물은 경우예요. 목록도 한 번만 읽어요.
    담임이 직접 쓴 답을 보낸 상담은 값이 "sent"라 정보를 더 달라는 말 대신 그 글을 보라고 해요."""
    ids = [str(req["id"]) for req in requests if (req["status"], req["type"]) == ("needs_info", "consultation")]
    if not ids:
        return {}
    return dict(connection.execute(text("""
        SELECT r.id,CASE WHEN (SELECT e.action='sent' AND EXISTS (SELECT FROM agent_reviews v WHERE v.org_id=e.org_id
                AND v.card_id=e.card_id AND v.purpose='manual') FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
            AND e.to_status IS NOT NULL ORDER BY e.id DESC LIMIT 1) THEN 'sent' ELSE 'open' END
        FROM requests r WHERE r.org_id=:org AND r.id=ANY(CAST(:ids AS uuid[]))
          AND EXISTS (SELECT FROM agent_dispatch d WHERE d.source_kind='request' AND d.source_id=r.id::text)
          AND NOT EXISTS (SELECT FROM cards c JOIN consultation_slots s ON (s.org_id,s.card_id)=(c.org_id,c.id)
            WHERE c.org_id=r.org_id AND c.request_id=r.id AND c.kind='consult_slots'
              AND c.status IN ('pending','in_review','unassigned') AND s.status='proposed')
    """), {"org": org_id, "ids": ids}).all())


def _consult_bookings(connection, org_id, requests):
    """확정했거나 끝난 상담의 시작 시각과 방식(대면/화상)이에요."""
    ids = [req["id"] for req in requests if req["type"] == "consultation"]
    if not ids:
        return {}
    return {row["request_id"]: (row["start"], row["mode"]) for row in connection.execute(text("""
        SELECT request_id, lower(period) AS start, mode FROM consultation_bookings
        WHERE org_id=:org AND request_id=ANY(:ids) AND status IN ('confirmed','done')
        ORDER BY (status = 'confirmed') ASC, created_at ASC, id ASC
    """), {"org": org_id, "ids": ids}).mappings().all()}


def _cancelled_consult_modes(connection, org_id, requests):
    """취소로 끝난 상담에 마지막으로 잡혀 있던 방식(대면/화상)이에요. 상세 취소 이력과 같은 값을 보여 줘요."""
    ids = [req["id"] for req in requests if req["type"] == "consultation" and req["status"] == "rejected"]
    if not ids:
        return {}
    return dict(connection.execute(text("""
        SELECT b.request_id, b.mode FROM consultation_bookings b
        WHERE b.org_id=:org AND b.request_id=ANY(:ids) AND b.status='cancelled'
        ORDER BY b.created_at ASC,
                 COALESCE((SELECT max(e.id) FROM events e
                           WHERE e.org_id=b.org_id AND e.request_id=b.request_id
                             AND e.action='cancelled' AND e.detail->>'booking_id'=b.id::text), 0) ASC,
                 b.id ASC
    """), {"org": org_id, "ids": ids}).all())


def _child_names(connection, org_id, requests):
    return dict(connection.execute(text("SELECT id,display_name FROM children WHERE org_id=:org AND id=ANY(:ids)"),
                                   {"org": org_id, "ids": [r["child_id"] for r in requests if r["child_id"]]}).all())


def consult_talk(connection, req, open_slots):
    """보호자가 다시 들어와도 지금까지의 상담 조율을 알게 하는 칸이에요: 상담 시간, 알린 때, 여쭤본 상태, 아직 답하지 않은 물음."""
    values = {"org": req["org_id"], "id": req["id"]}
    wish = slot_audit.saved_wish(connection, req["org_id"], req["id"]) or {}
    wishes = connection.execute(text("""
        SELECT detail->>'preferred_times' AS text,created_at AS at FROM events
        WHERE org_id=:org AND request_id=:id AND detail ? 'preferred_times' ORDER BY id
    """), values).mappings().all()
    asked = req["status"] == "awaiting_review" and connection.scalar(text("""
        SELECT EXISTS (SELECT FROM cards WHERE org_id=:org AND request_id=:id AND kind='reply_draft'
                       AND draft ? 'outside_hours' AND status IN ('pending','in_review','unassigned'))
    """), values)
    # 후보가 없을 때 앱이 정한 물음이에요. 담임이 보낸 글은 대화에 이미 있어요.
    question = connection.scalar(text("""
        SELECT c.draft->>'text' FROM cards c JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id)
        WHERE c.org_id=:org AND c.request_id=:id AND r.kind='needs_info' AND r.purpose='consultation'
          AND c.status IN ('pending','in_review','unassigned') ORDER BY c.created_at DESC,c.id DESC LIMIT 1
    """), values) if req["status"] == "needs_info" and not open_slots else None
    opens, closes = config.settings.work_hours
    return {"open_hours": {"opens": f"{opens:%H:%M}", "closes": f"{closes:%H:%M}"},
            "outside_hours": bool(wish.get("outside_hours")), "asked_teacher": bool(asked),
            "question": question, "wishes": [dict(row) for row in wishes]}


def linked(connection, req):
    """보호자에게 알릴 이어진 요청: 이 글에서 따로 접수한 부탁·질문과, 여러 날 부탁의 다른 날이에요."""
    rows = connection.execute(text("""
        SELECT r.id,r.type,r.status,r.care_date,'split' AS why,max(d.input_version) AS message_id
        FROM events e JOIN requests r ON r.org_id=e.org_id AND r.id::text=e.detail->>'care_split_request_id'
        LEFT JOIN agent_dispatch d ON d.org_id=e.org_id AND d.id::text=e.detail->>'dispatch_id'
        WHERE e.org_id=:org_id AND e.request_id=:id AND e.detail ? 'care_split_request_id'
        GROUP BY r.id ORDER BY r.created_at,r.id
    """), req).mappings().all()
    days = [dict(row, why=why, title=row["title"] if why == "med" else None) for row, why in together(req, [
        row for row in commands.day_group(connection, req) if row["id"] != req["id"]])] if req["type"] in CARE_REQUEST_TYPES else []
    return [*map(dict, rows), *days]


def _assignee_roles(connection, org_id, requests):
    ids = [str(r["assignee_id"]) for r in requests if r["assignee_id"]]
    return dict(connection.execute(text("SELECT id,role FROM users WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))"),
                                   dict(org=org_id, ids=ids)).all()) if ids else {}


def detail(user, request_id):
    from app.modules.orchestration import store

    with transaction() as connection:
        req = dict(scope.request_in_scope(user, request_id, connection=connection))
        req = _expire(connection, req)
        if req["type"] in CARE_REQUEST_TYPES:
            # 대화와 입력 판을 같은 순간으로 읽어요. 새 글이 판 조회 사이에 끼지 않게 해요.
            req = _lock(connection, request_id)
        values = {"id": request_id, "org": user.org_id, "parent": user.role == "parent"}
        messages = ports.display_messages(connection, user.org_id, request_id, user.id)
        parent = user.role == "parent"
        role = _assignee_roles(connection, user.org_id, [req]).get(req["assignee_id"])
        label = parent_label if parent else staff_label
        timeline = []
        events = connection.execute(text("""
            SELECT action,to_status,detail,created_at,action='sent' AND EXISTS (SELECT FROM agent_reviews v
                WHERE v.org_id=events.org_id AND v.card_id=events.card_id AND v.purpose='manual') AS by_hand
            FROM events WHERE request_id=:id AND org_id=:org
              AND (to_status IS NOT NULL OR (NOT :parent AND action='checked' AND detail ? 'scope_notice_kind'))
            ORDER BY id
        """), values).mappings().all()
        if not parent:
            agents = [m for m in messages if m["sender_type"] == "agent"]
            kinds = notice_kinds([m["id"] for m in agents], ((e["action"], e["detail"]) for e in events))
            for message in agents:
                message["scope_notice_kind"] = kinds.get(message["id"])
        for event in events:
            if event["to_status"] is None:
                continue
            name = label(event["to_status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                         cancelled_by_parent=event["detail"].get("cancelled_by_parent", False),
                         consult_cancelled=event["action"] == "cancelled",
                         # 상담 카드의 글을 보낸 기록은 시간 후보가 아니라 되묻기다.
                         **(dict(consult_question="sent" if event["by_hand"] else event["action"] == "sent") if parent else {}))
            stage = timeline_stage(event["to_status"])
            if not timeline or timeline[-1]["label"] != name or timeline[-1]["stage"] != stage:
                timeline.append({"label": name, "at": event["created_at"], "stage": stage})
        consultation = None
        if req["type"] == "consultation":
            slots = connection.execute(text("""
                SELECT s.id,s.teacher_id,s.room_id,c.id AS card_id,s.round,s.rank,lower(s.period) AS start,upper(s.period) AS end,r.name AS room,s.status
                FROM consultation_slots s JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
                JOIN rooms r ON (r.id,r.org_id)=(s.room_id,s.org_id)
                WHERE c.request_id=:id AND c.org_id=:org AND s.status<>'discarded' ORDER BY s.round,s.rank,s.id
            """), values).mappings().all()
            from app.modules.consultations import slots as timetable
            rules = {r["teacher_id"]: timetable.slot_rules(connection, user.org_id, r["teacher_id"]) for r in slots}
            slots = [r for r in slots if r["status"] != "proposed" or r["start"] <= datetime.now(KST) or timetable.still_available(
                connection, dict(id=r["card_id"], org_id=user.org_id, assignee_id=r["teacher_id"]), r,
                rules[r["teacher_id"]], mode=req["consult_mode"])]
            booking = bookings.confirmed(connection, user.org_id, request_id)
            chosen_rows = connection.execute(text("""
                SELECT s.id,s.card_id,s.round,s.rank,s.chosen_at,lower(s.period) AS start,upper(s.period) AS end,r.name AS room,s.status
                FROM consultation_slots s JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
                JOIN rooms r ON (r.id,r.org_id)=(s.room_id,s.org_id)
                WHERE c.request_id=:id AND c.org_id=:org AND s.chosen_at IS NOT NULL
                ORDER BY s.chosen_at DESC,s.card_id,s.round DESC,s.rank,s.id
            """), values).mappings().all()
            current_chosen = [row for row in slots if row["status"] == "chosen_by_parent"]
            if booking:
                confirmed_slot = next((row for row in slots if row["status"] == "confirmed"), None)
                group = ((confirmed_slot["card_id"], confirmed_slot["round"]) if confirmed_slot
                         else ((chosen_rows[0]["card_id"], chosen_rows[0]["round"]) if chosen_rows else None))
                chosen_slots = sorted(
                    (row for row in chosen_rows if (row["card_id"], row["round"]) == group),
                    key=lambda row: (row["round"], row["rank"], row["id"]),
                ) if group else []
            elif current_chosen:
                chosen_slots = current_chosen
            elif req["status"] in ("completed", "rejected") and chosen_rows:
                group = (chosen_rows[0]["card_id"], chosen_rows[0]["round"])
                chosen_slots = sorted(
                    (row for row in chosen_rows if (row["card_id"], row["round"]) == group),
                    key=lambda row: (row["round"], row["rank"], row["id"]),
                )
            else:
                chosen_slots = []
            consultation = {"slots": [{"id": row["id"], "period": {"start": row["start"], "end": row["end"]},
                                       "room": row["room"], "status": row["status"]} for row in slots],
                            "chosen_slots": [{"id": row["id"], "period": {"start": row["start"], "end": row["end"]},
                                              "room": row["room"], "status": row["status"]} for row in chosen_slots],
                            "booking": booking,
                            "requested_mode": req["consult_mode"],
                            "off_wish": slot_audit.off_wish(connection, user.org_id, request_id, [
                                row for row in slots if row["status"] == "proposed"], datetime.now(KST),
                                mixed=store.started_design(connection, "request", request_id) == "a"),
                            **consult_talk(connection, req, slots),
                            "cancellations": cancellation.history(connection, user.org_id, request_id)}
        rejection = connection.execute(text("""
            SELECT a.reason_code,a.reason_text FROM approvals a JOIN cards c ON (c.id,c.org_id)=(a.card_id,a.org_id)
            WHERE c.request_id=:id AND c.org_id=:org AND a.decision='dismiss' ORDER BY a.id DESC LIMIT 1
        """), values).mappings().one_or_none() if req["status"] == "rejected" else None
        sources = connection.execute(text("""
            SELECT d.title AS document_title,d.doc_type,ch.location,d.effective_from
            FROM cards c JOIN card_evidence e ON (e.card_id,e.org_id)=(c.id,c.org_id)
            JOIN document_chunks ch ON (ch.id,ch.org_id)=(e.chunk_id,e.org_id)
            JOIN documents d ON (d.id,d.org_id)=(ch.document_id,ch.org_id)
            WHERE c.request_id=:id AND c.org_id=:org AND (NOT :parent OR d.visibility IN ('parents','all'))
              AND EXISTS (SELECT 1 FROM approvals a WHERE (a.card_id,a.org_id)=(c.id,c.org_id)
                          AND a.decision IN ('approve','edit_approve'))
              AND (d.doc_type<>'law' OR d.source<>'public_api'
                   OR (split_part(d.title,' ',1)<>'' AND strpos(coalesce(c.draft->>'text',''),split_part(d.title,' ',1))>0))
            ORDER BY c.created_at,c.id,e.rank,ch.id
        """), values).mappings().all() if req["status"] in ("sent_or_booked", "completed") else []
        if parent:
            from app.modules.documents.public_title import public_title

            sources = [dict(row, document_title=public_title(row["doc_type"], row["effective_from"]))
                       for row in sources]
        care_state = care.view(connection, req) if req["type"] in CARE_REQUEST_TYPES else None
        if care_state:
            req["missing_fields"] = care_state["missing_fields"]
            rejection = care_state["rejection"] if req["status"] == "rejected" else None
        cancelled_by_parent = bool(care_state and care_state["cancelled_by_parent"])
        consult_cancelled = cancellation.is_cancelled(connection, req)
        return {"request": {**request_work(req["status"]), "resolution": resolution(req["status"], cancelled_by_parent, consult_cancelled),
                            **{key: req[key] for key in (
                    "id", "type", "title", "status", "missing_fields", "parent_confirmed_at", "created_at", "updated_at", "child_id")},
                    "child_name": _child_names(connection, user.org_id, [req]).get(req["child_id"]), "assignee_role": role,
                    "status_label": label(req["status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                                          cancelled_by_parent=cancelled_by_parent,
                                          consult_cancelled=consult_cancelled,
                                          **(dict(consult_question=_consult_questions(connection, user.org_id, [req]).get(req["id"], False),
                                                    intent=req["intent"], assignee_role=role) if parent else {})),
                    "hold_until": _hold_until(connection, req), "source_note": source_note(connection, req)},
                "messages": messages, "sources": [dict(row) for row in sources],
                "timeline": timeline, "consultation": consultation,
                "linked": linked(connection, req) if parent else [],
                "care": care_state, "rejection": dict(rejection) if rejection else None}


def listing(user, status, page, size, sort, answered_by=None, classroom_id=None, type=None, *, waiting_only=False):
    if user.role != "parent":
        return staff_listing(user, status, page, size, sort, answered_by, classroom_id, type, waiting_only=waiting_only)
    with transaction() as connection:
        # 본인 요청의 만료를 먼저 반영한 뒤 상태·정렬·쪽 나누기를 적용해요.
        rows = connection.execute(text("""
            SELECT * FROM requests WHERE org_id=:org AND requester_id=:user
              AND (child_id IS NULL OR EXISTS (
                  SELECT 1 FROM child_guardians g
                  WHERE (g.org_id,g.child_id,g.user_id)=(requests.org_id,requests.child_id,:user)))
              ORDER BY id
        """), {"org": user.org_id, "user": user.id}).mappings().all()
        due = _expire_due(connection, user.org_id, [row["id"] for row in rows])
        requests = [_expire(connection, dict(row)) if row["id"] in due else dict(row) for row in rows]
        requests = [req for req in requests if status is None or req["status"] == status]
        requests.sort(key=lambda req: (req[sort.lstrip("-")], str(req["id"])), reverse=sort.startswith("-"))
        items = []
        shown = requests[(page-1)*size:page*size]
        cancelled = cancellation.cancelled(connection, user.org_id, [req["id"] for req in shown])
        holds = _hold_untils(connection, shown)
        questions = _consult_questions(connection, user.org_id, shown)
        names = _child_names(connection, user.org_id, shown)
        booked = _consult_bookings(connection, user.org_id, shown)
        cancelled_modes = _cancelled_consult_modes(connection, user.org_id, shown)
        roles = _assignee_roles(connection, user.org_id, shown)
        for req in shown:
            action = None
            question = questions.get(req["id"], False)
            by_parent = (req["type"] in CARE_REQUEST_TYPES and req["status"] == "rejected"
                         and care.view(connection, req)["cancelled_by_parent"])
            if req["status"] == "needs_info":
                action = (CONSULT_REPLIED if question == "sent" else
                          "시간을 골라 주세요" if req["type"] == "consultation" and not question else "정보를 더 알려 주세요")
            if req["type"] == "complaint" and req["status"] == "sent_or_booked" and req["parent_confirmed_at"] is None:
                action = "답변을 확인해 주세요"
            start, mode = booked.get(req["id"], (None, None))
            items.append({**request_work(req["status"]), **{key: req[key] for key in ("id", "type", "title", "status", "updated_at", "child_id", "created_at")},
                          "child_name": names.get(req["child_id"]), "consult_start": start,
                          "consult_mode": (mode or cancelled_modes.get(req["id"]) or req.get("consult_mode")) if req["type"] == "consultation" else None,
                          "resolution": resolution(req["status"], by_parent, req["id"] in cancelled),
                          "status_label": parent_label(req["status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                                                       cancelled_by_parent=by_parent,
                                                       consult_cancelled=req["id"] in cancelled, consult_question=question,
                                                       intent=req["intent"], assignee_role=roles.get(req["assignee_id"])),
                          "next_action": action, "care_date": (req.get("care_date") if req["care_detail"].get("split_date_unclear") else req.get("care_date") or req["created_at"].astimezone(KST).date())
                          if req["type"] in CARE_REQUEST_TYPES else None,
                          "copied_from": req["care_detail"].get("copied_from") if req["type"] in CARE_REQUEST_TYPES else None,
                          "hold_until": holds.get(req["id"]), "urgent": "urgent" in (req["urgency"], req["risk_level"])})
        return {"items": items, "total": len(requests), "page": page, "size": size}


def _waiting_info(connection, user, shown):
    """목록의 아직 안 끝난 요청마다 기다리는 상태와 열린 카드 번호를 한 번에 읽어요."""
    open_reqs = [req for req in shown if req["type"] not in CARE_REQUEST_TYPES
                 and req["status"] not in ("sent_or_booked", "completed", "rejected")]
    if not open_reqs:
        return {}
    by_request = {}
    for row in connection.execute(text("""
        SELECT c.request_id,c.id AS card_id,c.kind,c.status,c.assignee_id,u.role AS assignee_role,
               EXISTS (SELECT 1 FROM consultation_slots s
                       WHERE (s.org_id,s.card_id)=(c.org_id,c.id) AND s.status='proposed') AS has_proposed
        FROM cards c
        JOIN requests r ON (r.id,r.org_id)=(c.request_id,c.org_id)
        LEFT JOIN users u ON (u.id,u.org_id)=(c.assignee_id,c.org_id)
        WHERE c.org_id=:org AND c.request_id=ANY(CAST(:ids AS uuid[]))
          AND c.kind<>'director_report' AND c.status IN ('pending','in_review','unassigned','on_hold')
          AND (:director OR c.assignee_id=:user OR EXISTS (
               SELECT 1 FROM classroom_staff s WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id
                 AND s.user_id=:user
                 AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                 AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)))
        ORDER BY c.created_at DESC,c.id DESC
    """), {"org": user.org_id, "ids": [str(req["id"]) for req in open_reqs],
           "user": user.id, "director": user.role == "director"}).mappings():
        by_request.setdefault(row["request_id"], []).append(dict(row))
    return {req["id"]: waiting_state(user, req["type"], req["status"], by_request.get(req["id"], ()),
                                     in_class=req["in_class"])
            for req in open_reqs}


def staff_listing(user, status, page, size, sort, answered_by, classroom_id, type, *, waiting_only=False):
    with transaction() as connection:
        if classroom_id:
            scope.classroom_in_scope(user, classroom_id, connection=connection)
        rows = connection.execute(text("""
            SELECT r.*,c.display_name AS child_name,u.display_name AS requester_name,
                (:director OR EXISTS (SELECT 1 FROM classroom_staff s
                  WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id AND s.user_id=:user
                    AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                    AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE))) AS in_class,
                CASE WHEN EXISTS (SELECT 1 FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
                    AND e.action='out_of_scope_answered') THEN 'agent'
                WHEN r.status IN ('sent_or_booked','completed') OR EXISTS (
                    SELECT 1 FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
                    AND e.to_status IN ('sent_or_booked','completed')) THEN 'staff'
                -- A는 안내를 checked 이력에 남겨요. 담임이 처리할 카드가 따로 있으면 그 카드에서 찾게 두고 여기선 빼요.
                WHEN EXISTS (SELECT 1 FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
                    AND e.action='checked' AND e.detail ? 'scope_notice_kind')
                  AND NOT EXISTS (SELECT 1 FROM cards k WHERE k.org_id=r.org_id AND k.request_id=r.id
                    AND k.kind<>'director_report') THEN 'agent' END AS answered_by
            FROM requests r
            LEFT JOIN children c ON (c.id,c.org_id)=(r.child_id,r.org_id)
            JOIN users u ON (u.id,u.org_id)=(r.requester_id,r.org_id)
            WHERE r.org_id=:org
              AND (CAST(:class AS uuid) IS NULL OR r.classroom_id=CAST(:class AS uuid))
              AND (CAST(:type AS text) IS NULL OR r.type=:type)
              AND (NOT :waiting_only OR r.status NOT IN ('sent_or_booked','completed','rejected'))
              AND (:director OR EXISTS (SELECT 1 FROM classroom_staff s
                WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id AND s.user_id=:user
                  AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                  AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE))
                -- 다른 반 요청도 카드를 재배정받았으면 보여요(상세 request_in_scope와 같은 예외, 기획서 2.4).
                OR EXISTS (SELECT 1 FROM cards k WHERE k.org_id=r.org_id AND k.request_id=r.id AND k.assignee_id=:user))
            ORDER BY r.id
        """), {"org": user.org_id, "class": classroom_id, "type": type, "waiting_only": waiting_only,
               "user": user.id, "director": user.role == "director"}).mappings().all()
        requests = []
        # 요청마다 만료 조회를 따로 하지 않고, 만료될 요청만 한 번에 골라 처리해요(성주 #365 리뷰).
        due = _expire_due(connection, user.org_id, [row["id"] for row in rows])
        for row in rows:
            req = dict(row)
            if req["id"] in due:
                req.update(_expire(connection, req))
            if (status is None or req["status"] == status) and (answered_by is None or req["answered_by"] == answered_by):
                requests.append(req)
        if waiting_only:
            waiting = _waiting_info(connection, user, requests)
            requests = [req for req in requests if waiting.get(req["id"], (None, None))[0] is not None]
        requests.sort(key=lambda r: (r[sort.lstrip("-")], str(r["id"])), reverse=sort.startswith("-"))
        items = []
        shown = requests[(page-1)*size:page*size]
        consult_cancelled = cancellation.cancelled(connection, user.org_id, [req["id"] for req in shown])
        holds = _hold_untils(connection, shown)
        if not waiting_only:
            waiting = _waiting_info(connection, user, shown)
        for req in shown:
            is_care = req["type"] in CARE_REQUEST_TYPES
            cancelled = care.view(connection, req)["cancelled_by_parent"] if is_care and req["status"] == "rejected" else False
            wait_kind, wait_card = waiting.get(req["id"], (None, None))
            items.append({**request_work(req["status"]), **{k: req[k] for k in ("id", "type", "title", "status", "updated_at", "classroom_id",
                                               "child_id", "child_name", "requester_name", "answered_by")},
                          "intent": request_intent(req["type"], req["intent"]),
                          "resolution": resolution(req["status"], cancelled, req["id"] in consult_cancelled),
                          "status_label": staff_label(req["status"], req["type"], cancelled_by_parent=cancelled,
                                                      consult_cancelled=req["id"] in consult_cancelled),
                          "next_action": ("confirm" if req["status"] == "received" else
                                          "complete" if req["status"] == "assigned" else None) if is_care else None,
                          "hold_until": holds.get(req["id"]), "urgent": "urgent" in (req["urgency"], req["risk_level"]),
                          "waiting_state": wait_kind, "waiting_card_id": wait_card})
        return {"items": items, "total": len(requests), "page": page, "size": size}


def parent_message(connection, user, request_id, body, *, copied=False):
    from app.modules.orchestration import store

    scope.request_in_scope(user, request_id, connection=connection)
    require_complete(user, connection)
    req = _expire(connection, _lock(connection, request_id))
    msg, is_a = commands.add_message(connection, req, user, body)
    reopened = False
    if is_a:
        # 미뤄 둔 카드도 닫는다. 그대로 두면 새 글의 카드까지 보류에 묶여 아무도 답하지 못한다. 묻던 말은 새 카드가 이어 받는다.
        superseded = connection.execute(text(f"""
            SELECT * FROM cards WHERE request_id=:id AND kind IN ('director_report','consult_slots','reply_draft')
              AND status IN ('pending','in_review','unassigned','on_hold')
              AND NOT (kind='director_report' AND EXISTS (
                SELECT FROM agent_reviews r JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
                JOIN agent_holds h ON (h.org_id,h.dispatch_id)=(d.org_id,d.id)
                WHERE (r.org_id,r.card_id)=(cards.org_id,cards.id) AND {store.ASK}
                  AND h.code='H7' AND h.released_at IS NULL))
            ORDER BY id FOR NO KEY UPDATE
        """), {"id": request_id}).mappings().all()
    if req["type"] in CARE_REQUEST_TYPES:
        if req["type"] == "pickup":
            from app.core.pickup_notice import READ
            if READ in (req["care_detail"] or {}):
                connection.execute(text("UPDATE requests SET care_detail=care_detail-:key WHERE id=:id AND org_id=:org"),
                                   {"id": req["id"], "org": req["org_id"], "key": READ})
                req["care_detail"] = {k: v for k, v in req["care_detail"].items() if k != READ}
        version = care.view(connection, req)["version"] + 1
        set_status(connection, req, "received", action="message_added", actor_type="user", actor_id=user.id,
                   care_message=True, message_id=msg["id"], version=version, **({"copied": True} if copied else {}))
        from app.modules.daily_notes.notes import care_changed
        care_changed(connection, req, "care_message")
    elif is_a and req["status"] in ("escalated", "on_hold"):
        # 새 판의 보고 여부는 재분류로 정하고, 추가 글 알림은 새 카드가 생길 때 보낸다.
        set_status(connection, req, "received", action="message_added", actor_type="user", actor_id=user.id,
                   message_id=msg["id"])
    else:
        record(connection, req, "message_added", actor_type="user", actor_id=user.id, message_id=msg["id"])
    if is_a:
        from app.modules.cards.cards import touch

        # 접수 잠금 안에서 새 입력으로 대체된 카드와 연결 검토를 함께 닫는다.
        for row in superseded:
            touch(connection, dict(row, hold_until=None), "rejected")
            if row["kind"] == "consult_slots":
                schedule.discard_slots(connection, user.org_id, row["id"])
        if req["type"] == "consultation" and req["status"] in ("needs_info", "awaiting_review"):
            set_status(connection, req, "received", action="returned", actor_type="user", actor_id=user.id)
        elif req["type"] in ("inquiry", "complaint") and req["status"] == "sent_or_booked":
            set_status(connection, req, "received", action="returned", actor_type="user", actor_id=user.id)
        return msg, False
    if req["type"] in ("inquiry", "complaint") and (req["status"] == "sent_or_booked" or (
            req["status"] in ("awaiting_review", "escalated") and connection.scalar(text("""
                SELECT EXISTS (SELECT 1 FROM cards WHERE request_id=:id AND kind='reply_draft'
                               AND draft ? 'previous_text')
            """), {"id": request_id}))):
        card = card_commands.reopen_legacy_reply(connection, user.org_id, request_id)
        if card is None:
            from app.modules.requests.agent_stub import homeroom_teacher, new_card
            req["assignee_id"] = homeroom_teacher(connection, req)
            commands.assign(connection, user.org_id, request_id, req["assignee_id"])
            card = new_card(connection, req, "reply_draft", req["assignee_id"], {"previous_text": "", "text": ""})
        reopened = True
        commands.reset_confirmation(connection, req)
        set_status(connection, req, "escalated" if req["risk_level"] == "urgent" else "awaiting_review",
                   action="returned", card=card, actor_type="user", actor_id=user.id)
    return msg, reopened


def open_days(user, request_id, connection=None):
    """이 요청과, 여러 날로 함께 접수한 요청 가운데 끝나지 않은 다른 날이에요. 이 요청이 먼저예요."""
    with transaction() if connection is None else nullcontext(connection) as connection:
        days = commands.day_group(connection, scope.request_in_scope(user, request_id, connection=connection))
    return [request_id, *sorted(r["id"] for r in days if r["id"] != request_id and r["status"] not in ("completed", "rejected"))]


def message(user, request_id, body, *, background_tasks, all_days=False, enqueue_pickup=True):
    with transaction() as connection:
        # 양을 덧붙인 말이 첫날에만 붙으면 다음 날 선생님이 못 봐요
        ids = open_days(user, request_id, connection) if all_days else [request_id]
        msg, reopened = parent_message(connection, user, ids[0], body)
        for other in ids[1:]:
            parent_message(connection, user, other, body, copied=True)
    if reopened:  # 커밋한 뒤 처음 초안과 같은 일꾼이 새 글까지 넣은 대화로 다시 써요. 실패하면 빈 초안 그대로예요
        dispatch("redraft", request_id, background_tasks)
    if enqueue_pickup:
        from app.modules.requests import pickup_notice
        pickup_notice.enqueue(background_tasks, ids, mode="db")
    return {"message": msg}


def update_care(user, request_id, body, *, background_tasks=None, enqueue_pickup=True):
    result = care.update(user, request_id, body)
    if enqueue_pickup:
        from app.modules.requests import pickup_notice
        pickup_notice.enqueue(background_tasks, [request_id], mode="db")
    return result


def confirm(user, request_id):
    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = _lock(connection, request_id)
        commands.confirm(connection, req, user)
        return {"request": {key: req[key] for key in ("id", "status", "parent_confirmed_at")}}


def stream(user, request_id):
    from app.modules.requests.streams import stream_request
    return stream_request(user, request_id)
