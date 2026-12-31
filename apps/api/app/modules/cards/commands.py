"""CardPorts 진입점. 커밋은 호출자가 맡고 사람의 결정은 기존 결정 경로에만 둔다."""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.cards import audit
from app.core.errors import ApiError
from app.core.schedule import due_at
from app.modules.cards import ports
from app.modules.cards.ports import get_card, open_cards
from app.modules.cards.reviews import close_ask, link, public_kind, reject_dispatches, reserve, review_payload, reviews, save_review
from app.modules.orchestration.interfaces import CardDraft
from app.modules.requests.events import record

__all__ = ["get_card", "open_cards", "reviews", "save_review", "close_ask", "reject_dispatches", "save_card", "update_card",
           "replace_evidence", "save_approval"]


def _split(draft, evidence):
    if not isinstance(evidence, list) or not all(isinstance(item, dict) for item in evidence):
        raise ApiError(422, "VALIDATION_FAILED")
    fields = {"daily_note": "note_evidence", "daily_record": "record_evidence", "care_request": "care_evidence",
              "photo_activity": "photo_evidence"}
    content = {k: v for k, v in draft.items() if k not in fields.values()}
    chunks = {}
    for item in evidence:
        if item.get("chunk_id") is not None:
            chunk = item["chunk_id"]
            if type(chunk) is not int and not (isinstance(chunk, str) and chunk.isdecimal()):
                raise ApiError(422, "VALIDATION_FAILED")
            chunks.setdefault(int(chunk), item)
        elif item.get("source") in fields:
            content.setdefault(fields[item["source"]], []).append(item)
    return content, chunks


def _evidence(conn, org_id, card_id, chunks):
    values = dict(org=org_id, card=card_id)
    conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:card"), values)
    if chunks:
        conn.execute(text("""
            INSERT INTO card_evidence(org_id,card_id,rank,chunk_id,quote,score)
            VALUES (:org,:card,:rank,:chunk,:quote,:score)
        """), [dict(values, rank=rank, chunk=chunk, score=item.get("score"), quote=item.get("quote"))
               for rank, (chunk, item) in enumerate(chunks.items(), 1)])


def _reuse_confirmation(conn, org_id, item, req, row, draft):
    kind = public_kind(item, draft.kind)
    if req and kind == "consult_slots":
        # 새 보호자 글로 닫힌 H7 담임 확인 창구만 같은 카드로 이어 준다.
        confirmation = conn.execute(text("""
            SELECT c.* FROM cards c JOIN agent_reviews r ON (r.card_id,r.org_id)=(c.id,c.org_id)
            WHERE c.org_id=:org AND c.request_id=:rid AND c.kind='consult_slots' AND c.status='rejected'
              AND c.draft='{}'::jsonb AND r.kind='consult_slots' AND r.purpose='manual'
              AND r.status='rejected' AND r.input_version<:input
            ORDER BY c.created_at DESC,c.id LIMIT 1 FOR NO KEY UPDATE OF c
        """), dict(org=org_id, rid=req["id"], input=item["input_version"])).mappings().one_or_none()
        if confirmation:
            conn.execute(text("""
                UPDATE agent_reviews SET card_id=NULL WHERE org_id=:org AND card_id=:card AND status='rejected'
            """), dict(org=org_id, card=confirmation["id"]))
            return conn.execute(text("""
                UPDATE cards SET assignee_id=:owner,status=:status,closed_at=NULL,
                    version=version+1,updated_at=clock_timestamp()
                WHERE org_id=:org AND id=:card RETURNING *
            """), dict(org=org_id, card=confirmation["id"], owner=row["assignee_id"],
                       status=row["status"])).mappings().one()


def _create(conn, org_id, item, req, row, draft):
    kind = public_kind(item, draft.kind)
    subject = None
    if kind == "daily_note":
        subject = UUID(str(item["source_id"]))
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), dict(key=f"batch:{subject}"))
        existing = conn.execute(text("""
            SELECT * FROM cards WHERE org_id=:org AND subject_type='daily_note_batch' AND subject_id=:batch
              AND kind='daily_note' AND status<>'rejected' FOR NO KEY UPDATE
        """), dict(org=org_id, batch=subject)).mappings().one_or_none()
        if existing:
            return existing
        content = {"summary": "반 알림장 확인"}
        due = due_at(item["created_at"], kind=kind)
    else:
        if not req or (kind == "director_report" and (not row["assignee_id"] or item["work_type"] == "consult_prep")):
            raise ApiError(409, "INVALID_TRANSITION")
        if kind != "director_report" and req["type"] != item["work_type"]:
            raise ApiError(409, "INVALID_TRANSITION")
        content = dict(row["payload"] if kind == "director_report" else draft.payload)
        due = due_at(req["created_at"], req["type"], req["risk_level"], kind)
    check = content.pop("check_result", None)
    attempts = content.pop("check_attempts", 0)
    evidence = content.pop("evidence", [])
    content, chunks = _split(content, evidence)
    card = dict(conn.execute(text("""
        INSERT INTO cards(org_id,kind,request_id,subject_type,subject_id,assignee_id,status,due_at,
                          draft,check_result,check_attempts)
        VALUES (:org,:kind,:rid,:subject_type,:subject,:owner,:status,:due,
                CAST(:draft AS jsonb),CAST(:check AS jsonb),:attempts) RETURNING *
    """), dict(org=org_id, kind=kind, rid=req["id"] if req else None, subject=subject,
               subject_type="daily_note_batch" if subject else None, owner=row["assignee_id"], status=row["status"],
               due=due, draft=json.dumps(content), check=json.dumps(check) if check is not None else None,
               attempts=attempts)).mappings().one())
    if chunks:
        _evidence(conn, org_id, card["id"], chunks)
    record(conn, req, "escalated" if kind == "director_report" else "created", card=card,
           actor_type="agent", agent_name="supervisor", trace_id=item["trace_id"])
    return card


def record_initial_draft(conn, req, card):
    """접수 잠금 안에서 첫 초안만 기록한다. 재점검으로 바뀐 판은 _replace가 기록한다."""
    if not conn.scalar(text("""
        SELECT EXISTS (SELECT FROM events WHERE org_id=:org AND card_id=:card AND action='drafted')
    """), dict(org=req["org_id"], card=card["id"])):
        record(conn, req, "drafted", card=card, actor_type="agent", agent_name="document")


def _recheck_reply(conn, item, row, draft):
    from agents.compare.holds import answer_gap
    from app.modules.orchestration import store

    payload = draft.payload.copy()
    if (not payload.get("text") or not payload.get("evidence") or answer_gap(payload)
            or not (payload.get("check_result") or {}).get("passed")):
        return
    org, cid = item["org_id"], row["card_id"]
    # 같은 검토판의 재점검 요청자만 H3·H2 해제자로 기록한다. 단순 재전달은 제외한다.
    holds = conn.execute(text("""
        SELECT h.id,h.code,e.actor_id FROM agent_holds h JOIN events e ON e.org_id=h.org_id
        WHERE h.org_id=:org AND h.dispatch_id=:key AND h.code IN ('H3','H2') AND h.released_at IS NULL
          AND e.action='checked' AND e.actor_type='user' AND e.detail->>'review_action'='recheck'
          AND e.detail->>'review_id'=:review AND e.detail->>'draft_version'=:version
        ORDER BY h.code,e.id DESC
    """), dict(org=org, key=item["id"], review=str(row["id"]), version=str(row["version"]))).mappings().all()
    if not holds:
        return
    by_code = {}
    for hold in holds:
        by_code.setdefault(hold["code"], hold)
    card = get_card(conn, org, cid)
    updated = False
    if not card["draft"].get("text"):
        changes = {k: payload.pop(k) for k in ("evidence", "check_result", "check_attempts") if k in payload}
        update_card(conn, org, cid, card["version"], dict(changes, draft=payload))
        updated = get_card(conn, org, cid)["version"] == card["version"] + 1
    if updated and "H3" in by_code:
        store.release_hold(conn, org, by_code["H3"]["id"], by_code["H3"]["actor_id"], reason="reply_rechecked")
    if "H2" in by_code and (updated or card["draft"].get("text")):
        store.release_hold(conn, org, by_code["H2"]["id"], by_code["H2"]["actor_id"], reason="reply_rechecked")


def save_card(conn: Connection, org_id: UUID, dispatch_id: UUID, draft: CardDraft) -> UUID:
    """공개 가능한 초안만 저장한다. 비공개 기록·원장 부재는 save_review로 대기한다."""
    with conn.begin_nested():
        item, req, row = reserve(conn, org_id, dispatch_id, draft)
        if row["card_id"]:
            if draft.kind == "reply_draft" and item["attempt"] > 1:
                _recheck_reply(conn, item, row, draft)
            return row["card_id"]
        card = (_reuse_confirmation(conn, org_id, item, req, row, draft)
                or _create(conn, org_id, item, req, row, draft))
        link(conn, org_id, row, card)
        return card["id"]


def _drafted_version(conn, card):
    """원장이 말만 남겼거나 담당을 바꿨거나 위험을 다시 나눈 판은 빼고 세요. 초안은 아무도 손대지 않아서 AI가 다시 점검해 채울 수 있어요."""
    notes = set(conn.scalars(text("SELECT card_version FROM approvals WHERE org_id=:org_id AND card_id=:id AND decision='instruct'"), card))
    last_drafted_id = conn.scalar(text("""
        SELECT coalesce(max(id), 0) FROM events
        WHERE org_id=:org_id AND card_id=:id AND action='drafted' AND actor_type='agent'
    """), card)
    non_edits = conn.scalar(text("""
        SELECT count(*) FROM events
        WHERE org_id=:org_id AND card_id=:id AND id>:since AND action IN ('reassigned', 'risk_reclassified')
    """), dict(card, since=last_drafted_id))
    version = card["version"]
    remaining = non_edits
    while True:
        if version - 1 in notes:
            version -= 1
        elif remaining > 0 and version > 1:
            version -= 1
            remaining -= 1
        else:
            break
    return version


def _replace(conn, org_id, card_id, expected, changes, *, scope=None):
    from app.modules.cards.cards import version
    from app.modules.requests.redraft import _reopened

    initial = get_card(conn, org_id, card_id)
    req = ports.request(conn, org_id, initial["request_id"], lock=True) if initial["request_id"] else None
    card = get_card(conn, org_id, card_id, lock=True)
    if scope is not None and (
        not req or card["request_id"] != req["id"]
        or (req["org_id"], req["classroom_id"], req["child_id"]) != (scope.org_id, scope.classroom_id, scope.child_id)
    ):
        raise PermissionError("조회한 원·반·아이와 카드의 접수가 달라요")
    if expected is not None:
        version(conn, card, expected, approval=False)
    args = dict(org=org_id, id=card_id, version=card["version"])
    drafted = _drafted_version(conn, card)
    untouched = drafted == 1 or _reopened(card) or conn.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM events WHERE org_id=:org AND card_id=:id AND action='drafted'
                       AND actor_type='agent' AND detail->>'card_version'=CAST(:version AS text))
    """), dict(args, version=drafted))
    protected = conn.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM agent_reviews WHERE org_id=:org AND card_id=:id
                       AND status NOT IN ('pending','unassigned','rejected'))
    """), args)
    if protected or not untouched or card["status"] not in ("pending", "unassigned"):
        # 기한을 임의로 정하거나 발송본을 다시 열지 않는다. 별도 검토에서 사람에게 넘긴다.
        held = conn.execute(text("""
            UPDATE agent_reviews SET status='on_hold',version=version+1,updated_at=clock_timestamp()
            WHERE org_id=:org AND card_id=:id AND status NOT IN ('on_hold','rejected')
        """), args)
        if held.rowcount:
            record(conn, req, "held", card=card, actor_type="agent", agent_name="supervisor")
        return
    version(conn, card, card["version"])
    draft, chunks = _split(changes.get("draft", card["draft"]), changes.get("evidence", []))
    if card["kind"] == "director_report":
        draft = review_payload(card["kind"], draft)
    if "previous_text" in card["draft"]:
        draft["previous_text"] = card["draft"]["previous_text"]
    checks = changes if "draft" in changes else card
    check = checks.get("check_result")
    updated = conn.scalar(text("""
        UPDATE cards SET draft=CAST(:draft AS jsonb),check_result=CAST(:check AS jsonb),check_attempts=:attempts,
                         updated_at=clock_timestamp(),version=version+1
        WHERE org_id=:org AND id=:id AND version=:version RETURNING version
    """), dict(args, draft=json.dumps(draft), check=json.dumps(check) if check is not None else None,
               attempts=checks.get("check_attempts", 0)))
    _evidence(conn, org_id, card_id, chunks)
    audit.redraft_card(conn, req, args)
    conn.execute(text("""
        UPDATE agent_reviews SET payload=CAST(:payload AS jsonb),version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND card_id=:id AND status IN ('pending','unassigned')
    """), dict(args, payload=json.dumps(review_payload(card["kind"], draft))))
    from app.modules.orchestration import store
    if req is None or store.started_design(conn, "request", req["id"]) == "a":
        record(conn, req, "drafted", card=card, actor_type="agent", agent_name="supervisor", card_version=updated)


def resume_expired_hold(conn, card):
    """접수와 카드를 잠근 뒤 기한이 지난 보류만 한 번 해제한다."""
    row = conn.execute(text("""
        UPDATE cards SET status='pending',hold_until=NULL,version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org_id AND id=:id AND status='on_hold' AND hold_until<=CURRENT_DATE
        RETURNING *
    """), card).mappings().one_or_none()
    return dict(row) if row else None


def append_legacy_law(conn, card, evidence):
    """기존 인용 순서와 편집판을 유지하고 새 조문만 뒤에 붙인다."""
    conn.execute(text("""
        INSERT INTO card_evidence(card_id, org_id, chunk_id, rank, score, quote)
        SELECT :card, :org, :chunk, coalesce(max(rank), 0) + 1, :score, :quote
        FROM card_evidence WHERE org_id=:org AND card_id=:card
        ON CONFLICT (card_id, chunk_id) DO NOTHING
    """), dict(card=card["id"], org=card["org_id"], chunk=evidence["chunk_id"],
               score=evidence["score"], quote=evidence["quote"]))


def mark_legacy_law_unchecked(conn, card):
    conn.execute(text("""
        UPDATE cards SET draft = draft || '{"law_unchecked": true}'::jsonb
        WHERE org_id=:org_id AND id=:id
    """), card)


def link_legacy_thread(conn, request_id, route, thread):
    kind = "consult_slots" if route == "consultation" else "reply_draft"
    card_id = conn.scalar(text("""SELECT id FROM cards WHERE request_id=:id AND kind=:kind
        ORDER BY created_at DESC,id DESC LIMIT 1"""), dict(id=request_id, kind=kind))
    if card_id and conn.execute(text("""UPDATE cards SET graph_thread_id=:thread WHERE id=:card
        AND (graph_thread_id IS NULL OR graph_thread_id=:thread)"""), dict(card=card_id, thread=thread)).rowcount != 1:
        raise ValueError("카드의 그래프 연결이 달라요")
    return str(card_id) if card_id else None


def recover_legacy_reply_thread(conn, rejected_id, request_id, thread):
    """옛 반려 결정과 같은 거래에서 생성·작성한 회신 한 장만 승인 대기에 연결한다."""
    # 결정·카드·이력의 created_at은 모두 now() 기본값이다. 복원 뒤에도 남는 시각과 이력 순서를 대조한다.
    reply = conn.execute(text("""
        SELECT c.id,c.graph_thread_id FROM events r
        JOIN approvals a ON (a.org_id,a.card_id,a.created_at)=(r.org_id,r.card_id,r.created_at)
            AND a.decided_by=r.actor_id AND a.decision='reject'
        JOIN events e ON (e.org_id,e.request_id,e.created_at)=(r.org_id,r.request_id,r.created_at)
        JOIN cards c ON (c.org_id,c.request_id,c.id,c.created_at)=(e.org_id,e.request_id,e.card_id,e.created_at)
        JOIN events d ON (d.org_id,d.request_id,d.card_id,d.created_at)=(e.org_id,e.request_id,e.card_id,e.created_at)
        WHERE r.request_id=:request AND r.card_id=:old AND r.action='rejected'
          AND r.id<e.id AND e.id<d.id AND e.action='created' AND NOT e.detail ? 'replaces'
          AND c.id<>:old AND c.kind='reply_draft' AND d.action='drafted' AND d.to_status='awaiting_review'
          AND (c.graph_thread_id IS NULL OR c.graph_thread_id=:thread)
        FOR NO KEY UPDATE OF c
    """), dict(request=request_id, old=rejected_id, thread=thread)).one_or_none()
    if reply is None:
        return None
    if reply.graph_thread_id is None:
        conn.execute(text("UPDATE cards SET graph_thread_id=:thread WHERE id=:id AND graph_thread_id IS NULL"),
                     dict(thread=thread, id=reply.id))
    return reply.id


def reopen_legacy_reply(conn, org_id, request_id):
    """가장 최근 회신을 다시 연다. 연달아 글이 오면 마지막으로 쓴 문안을 보존한다."""
    card = conn.execute(text("""
        SELECT id,draft FROM cards WHERE org_id=:org AND request_id=:request AND kind='reply_draft'
        ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE
    """), dict(org=org_id, request=request_id)).mappings().one_or_none()
    if card is None:
        return None
    draft = card["draft"]
    previous = draft.get("text") or draft.get("previous_text", "")
    reopened = dict(draft, previous_text=previous, text="")
    return dict(conn.execute(text("""
        UPDATE cards SET status=CASE WHEN assignee_id IS NULL THEN 'unassigned' ELSE 'pending' END,
            closed_at=NULL,hold_until=NULL,version=version+1,updated_at=clock_timestamp(),
            draft=CAST(:draft AS jsonb),check_result=NULL WHERE org_id=:org AND id=:id RETURNING *
    """), dict(org=org_id, id=card["id"], draft=json.dumps(reopened))).mappings().one())


def save_legacy_redraft(conn, req, card, result):
    """다시 열린 빈 카드의 기존 검사 횟수를 유지하고 근거와 문안만 교체한다."""
    draft, chunks = _split(card["draft"], result["evidence"])
    saved = dict(conn.execute(text("""
        UPDATE cards SET draft=CAST(:draft AS jsonb),check_result=CAST(:check AS jsonb),version=version+1,
            updated_at=clock_timestamp() WHERE id=:id RETURNING *
    """), dict(id=card["id"], draft=json.dumps(draft), check=json.dumps(result.get("check_result")))).mappings().one())
    _evidence(conn, card["org_id"], card["id"], chunks)
    record(conn, req, "drafted", card=saved, actor_type="agent", agent_name="document", redraft=True)
    return saved


def update_card(conn: Connection, org_id: UUID, card_id: UUID, version: int, changes: dict) -> None:
    if type(version) is not int or not isinstance(changes.get("draft"), dict) or changes.keys() - {
            "draft", "check_result", "check_attempts", "evidence"}:
        raise ApiError(422, "VALIDATION_FAILED")
    with conn.begin_nested():
        _replace(conn, org_id, card_id, version, changes)


def replace_evidence(conn: Connection, org_id: UUID, card_id: UUID, evidence: list[dict], *, scope=None) -> None:
    with conn.begin_nested():
        _replace(conn, org_id, card_id, None, {"evidence": evidence}, scope=scope)


def behind(item: dict, inputs: list[int]) -> bool:
    """카드가 맡은 글 뒤에 보호자가 더 썼는지. 후속 접수는 첫 글이 원 배정의 입력이고, 그 뒤 글은 후속 접수 자체의 새 판이다."""
    return bool(inputs) and inputs[-1] != (inputs[0] if item["followup_request_id"] else item["input_version"])


def parent_inputs(conn: Connection, org_id: UUID, request_id: UUID) -> list[int]:
    """카드가 뒤처졌는지 볼 보호자 글. 확정한 상담을 취소하고 카드를 다시 연 뒤로 새 글이 없으면, 그 카드가 지금까지의 글을 모두 맡은 것이라 비운다."""
    return parent_inputs_many(conn, org_id, [request_id]).get(str(request_id), [])


def parent_inputs_many(conn: Connection, org_id: UUID, request_ids) -> dict[str, list[int]]:
    """보호자 글과 마지막 취소 이후의 입력을 요청 여러 건에서 같은 순서로 읽는다."""
    ids = [str(i) for i in request_ids]
    if not ids:
        return {}
    reset = {str(row.request_id) for row in conn.execute(text("""
        SELECT request_id FROM events WHERE org_id=:org AND request_id=ANY(CAST(:ids AS uuid[]))
        GROUP BY request_id HAVING max(id) FILTER (WHERE action='cancelled')>
                                  coalesce(max(id) FILTER (WHERE action='message_added'),0)
    """), dict(org=org_id, ids=ids))}
    result = {key: [] for key in ids}
    remaining = [key for key in ids if key not in reset]
    if remaining:
        for row in conn.execute(text("""
            SELECT m.request_id,m.id FROM request_messages m JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
            WHERE m.org_id=:org AND m.request_id=ANY(CAST(:ids AS uuid[])) AND m.sender_type='user' AND u.role='parent'
            ORDER BY m.request_id,m.id
        """), dict(org=org_id, ids=remaining)):
            result[str(row.request_id)].append(row.id)
    return result


def _booking_reply(card, req):
    return bool(req and req["type"] == "consultation" and req["status"] not in ("completed", "rejected", "escalated")
                and card["kind"] in ("reply_draft", "director_report") and card["status"] in ("pending", "in_review", "unassigned"))


def after_booking(conn: Connection, card: dict, req: dict | None) -> bool:
    """시간을 확정한 뒤 보호자가 이어 쓴 글의 카드인지. 다시 잡는 동안에도 시간은 다시 연 상담 카드가 맡아서, 이 카드는 답만 하고 요청 상태를 바꾸지 않아요."""
    if not _booking_reply(card, req):
        return False
    return req["status"] == "sent_or_booked" or conn.scalar(text("""
        SELECT EXISTS (SELECT FROM consultation_bookings b JOIN consultation_slots s ON (s.id,s.org_id)=(b.slot_id,b.org_id)
          JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
          WHERE b.org_id=:org AND b.request_id=:request AND b.status='cancelled' AND b.created_at<:made
            AND c.status IN ('pending','in_review','unassigned','on_hold'))
    """), dict(org=card["org_id"], request=req["id"], made=card["created_at"]))



def after_booking_many(conn: Connection, org_id: UUID, cards: list[dict], request_rows: dict) -> dict[str, bool]:
    candidates = [c for c in cards if _booking_reply(c, request_rows.get(c["request_id"]))]
    result = {str(c["id"]): request_rows[c["request_id"]]["status"] == "sent_or_booked" for c in candidates}
    waiting = [c for c in candidates if not result[str(c["id"])]]
    if waiting:
        result.update({str(row.card_id): True for row in conn.execute(text("""
            SELECT DISTINCT asked.card_id
            FROM unnest(CAST(:ids AS uuid[]),CAST(:requests AS uuid[]),CAST(:made AS timestamptz[]))
              AS asked(card_id,request_id,made)
            JOIN consultation_bookings b ON b.org_id=:org AND b.request_id=asked.request_id
              AND b.status='cancelled' AND b.created_at<asked.made
            JOIN consultation_slots s ON (s.id,s.org_id)=(b.slot_id,b.org_id)
            JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
            WHERE c.status IN ('pending','in_review','unassigned','on_hold')
        """), dict(org=org_id, ids=[str(c["id"]) for c in waiting],
                   requests=[str(c["request_id"]) for c in waiting], made=[c["created_at"] for c in waiting]))})
    return result


def passed_over(conn: Connection, card: dict) -> bool:
    """새 글로 물러난 카드인지. 남은 질문은 새 글의 카드가 맡아서 이 카드로는 더 처리하지 못해요."""
    items = conn.execute(text("""
        SELECT d.followup_request_id,d.input_version FROM agent_reviews r
        JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id) WHERE r.org_id=:org AND r.card_id=:card
    """), dict(org=card["org_id"], card=card["id"])).mappings().all()
    inputs = parent_inputs(conn, card["org_id"], card["request_id"])
    return any(behind(item, inputs) for item in items)



def passed_over_many(conn: Connection, org_id: UUID, cards: list[dict]) -> dict[str, bool]:
    if not cards:
        return {}
    items = {}
    for row in conn.execute(text("""
        SELECT r.card_id,d.followup_request_id,d.input_version FROM agent_reviews r
        JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
        WHERE r.org_id=:org AND r.card_id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org_id, ids=[str(c["id"]) for c in cards])).mappings():
        items.setdefault(str(row["card_id"]), []).append(row)
    inputs = parent_inputs_many(conn, org_id, {c["request_id"] for c in cards})
    return {str(c["id"]): any(behind(item, inputs.get(str(c["request_id"]), []))
                             for item in items.get(str(c["id"]), [])) for c in cards}


def next_card(conn: Connection, card: dict) -> UUID | None:
    """물러난 카드 뒤의 새 글을 맡은 답장 카드예요. 여러 장이면 가장 앞 원문(이어 받은 질문)을 맡은 카드예요."""
    return conn.scalar(text("""
        SELECT c.id FROM cards c JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id)
        JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
        WHERE c.org_id=:org AND c.request_id=:request AND c.kind='reply_draft' AND c.status<>'rejected'
          AND d.input_version>(SELECT max(o.input_version) FROM agent_reviews x
              JOIN agent_dispatch o ON (o.org_id,o.id)=(x.org_id,x.dispatch_id) WHERE x.org_id=:org AND x.card_id=:card)
        ORDER BY d.input_version DESC,d.evidence_start,c.id LIMIT 1
    """), dict(org=card["org_id"], request=card["request_id"], card=card["id"]))


def save_approval(conn: Connection, org_id: UUID, card_id: UUID, version: int, actor_id: UUID,
                  decision: dict) -> None:
    get_card(conn, org_id, card_id)
    raise ApiError(403, "FORBIDDEN_ROLE")


def create_legacy_note_batch(conn: Connection, org_id: UUID, input_id: UUID, author_id: UUID, due) -> None:
    """기존 반 카드를 만들되 배정·검토·추가 이력을 만들지 않는다."""
    conn.execute(text("""
        INSERT INTO cards (org_id, subject_type, subject_id, kind, status, assignee_id, draft, due_at)
        VALUES (:org, 'daily_note_batch', :input, 'daily_note', 'pending', :author,
                '{"summary": "반 알림장 확인"}', :due)
    """), dict(org=org_id, input=input_id, author=author_id, due=due))


def requeue_legacy_note_batch(conn: Connection, input_id: UUID, trigger: str) -> None:
    """재전달 시각은 기존처럼 DB 시계로 기록한다. 이력·커밋은 호출자가 맡는다."""
    conn.execute(text("""
        UPDATE cards SET draft=draft || jsonb_build_object('draft_trigger',CAST(:trigger AS text),'draft_queued_at',clock_timestamp())
        WHERE subject_type='daily_note_batch' AND subject_id=:id
    """), dict(id=input_id, trigger=trigger))


def start_legacy_note_batch(conn: Connection, org_id: UUID, input_id: UUID, queued_at) -> dict:
    """DB 시계로 시작 시각과 음수가 아닌 큐 대기시간을 합치고 실행 metadata를 반환한다."""
    return conn.execute(text("""
        UPDATE cards SET draft=draft || jsonb_build_object(
            'queue_wait_ms', greatest(0,round(extract(epoch FROM clock_timestamp()-
                coalesce((draft->>'draft_queued_at')::timestamptz,:queued_at))*1000)),
            'draft_started_at', clock_timestamp())
        WHERE subject_type='daily_note_batch' AND subject_id=:id AND org_id=:org RETURNING draft
    """), dict(id=input_id, org=org_id, queued_at=queued_at)).scalar_one()


def merge_legacy_note_batch(conn: Connection, input_id: UUID, fields: dict, *, org_id: UUID | None = None) -> None:
    """기존 부가 정보만 합친다. 편집판·수정시각·상태와 호출처의 원 범위를 유지한다."""
    condition = " AND org_id=:org" if org_id is not None else ""
    conn.execute(text("""
        UPDATE cards SET draft=draft || CAST(:detail AS jsonb)
        WHERE subject_type='daily_note_batch' AND subject_id=:id
    """ + condition), dict(id=input_id, org=org_id, detail=json.dumps(fields)))
