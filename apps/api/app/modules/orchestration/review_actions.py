"""검토 결정은 기존 checked 이력에 남긴다. 공개 카드와 작업자가 쓴 검토안은 건드리지 않는다."""

from contextlib import nullcontext
from uuid import UUID

from sqlalchemy import text

from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.api.schemas.agent_reviews import ReviewResult, ReviewTarget
from app.core import scope, users
from app.core.constants import CARE_REQUEST_TYPES
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.request_rules import RECLASSIFY_TYPES, my_turn
from app.modules.consultations import notes, preparation
from app.modules.cards import audit as review_audit
from app.modules.documents.ports import other_child_names
from app.modules.orchestration import missing_fields, store
from app.modules.requests import commands
from app.modules.requests.events import set_status

_PRIVATE = ("consult_prep", "consult_summary")
# 날짜 충돌·근거 부족·사람 결정은 담당이 까닭을 문장으로 적는다. 다른 보류의 사유는 내부 값이다.
_NOTED = ("H1", "H3", "H8")


def visible(user, rooms, row):
    if row["org_id"] != user.org_id:
        return False
    teacher = user.role == "teacher" and (
        row["classroom_id"] in rooms or (row["card_id"] is not None and row["assignee_id"] == user.id)
    )
    if row["purpose"] in _PRIVATE or row["kind"] == "consult_summary" or row["work_type"] in _PRIVATE:
        return teacher and row["assignee_id"] == user.id
    if row["kind"] == "director_report":
        return user.role == "director" and row["assignee_id"] in (None, user.id)
    return user.role == "director" or teacher


def _corrected_again(conn, row):
    """이 정정 뒤에 같은 행사를 또 고쳤나요. 그러면 '맞는 날짜'가 이미 틀린 글이라 담임 할 일에서 뺀다.

    뒤 정정이 물린 값(고르지 않은 쪽)이 이 정정의 맞는 값과 같은 자료·같은 날이면 같은 행사다. 같은 날의 다른 행사는 이름으로 가른다.
    """
    return conn.scalar(text("""
        SELECT EXISTS (SELECT FROM event_checks c
            WHERE c.org_id=:org AND c.resolved_at IS NOT NULL AND c.id::text IN (
                SELECT detail->>'shared_check' FROM events WHERE org_id=:org AND action='checked'
                  AND detail->>'dispatch_id'=:dispatch AND detail ? 'shared_check')
              AND (coalesce((c.conflicts->0->>'cancelled')::boolean,false)
                   OR EXISTS (SELECT FROM event_checks n
                      CROSS JOIN LATERAL (SELECT c.conflicts->0->>'what' AS mine,n.conflicts->0->>'what' AS next) name
                      WHERE n.org_id=c.org_id AND n.id<>c.id AND n.choice IN ('new','old') AND n.resolved_at>c.resolved_at
                        AND NOT coalesce((n.conflicts->0->>'removed')::boolean,false)
                        AND CASE
                          WHEN c.conflicts->0 ? 'occasion' AND n.conflicts->0 ? 'occasion'
                            THEN c.conflicts->0->>'occasion'=n.conflicts->0->>'occasion'
                          ELSE (strpos(name.mine,name.next)>0 OR strpos(name.next,name.mine)>0)
                            AND EXISTS (SELECT FROM jsonb_array_elements(c.facts) told, jsonb_array_elements(n.facts) dropped
                              WHERE told->>'side'=c.choice AND dropped->>'side'<>n.choice AND told->'days'<>'[]'::jsonb
                                AND (told->'document_id',told->'days')=(dropped->'document_id',dropped->'days'))
                        END)))
    """), dict(org=row["org_id"], dispatch=str(row["dispatch_id"])))


def _current_target(conn, row, *, lock=False):
    if row["work_type"] == "correction":
        return not _corrected_again(conn, row)
    staff_child = row["source_kind"] == "staff_instruction" and row["child_id"]
    recording_report = row["work_type"] == "consult_summary" and row["kind"] == "director_report"
    if not staff_child and not recording_report and (row["work_type"] != "consult_prep" or not row["child_id"]):
        return True
    try:
        source_id = UUID(row["source_id"])
        if staff_child:
            from app.modules.orchestration.staff_instructions import preparation_scope

            current = preparation_scope(conn, row["org_id"], source_id, row["work_type"])
            return (current.classroom_id, current.child_id) == (row["classroom_id"], row["child_id"]) and (
                row["kind"] == "director_report" or current.teacher_id == row["assignee_id"])
        if recording_report:
            # 결정이 끝날 때까지 반 이동과 직렬화한다. 목록 조회는 잠그지 않는다.
            if lock and not conn.scalar(text("""
                SELECT id FROM children WHERE org_id=:org AND id=:child AND classroom_id=:room FOR SHARE
            """), dict(org=row["org_id"], child=row["child_id"], room=row["classroom_id"])):
                return False
            booking_id = notes.recording_booking(conn, row["org_id"], source_id, row["assignee_id"], lock=lock)
            if booking_id is None:
                return False
        else:
            booking_id = source_id
        current = preparation._scope(conn, row["org_id"], booking_id)
    except (ApiError, PermissionError, LookupError, ValueError):
        return False
    return (current.teacher_id, current.classroom_id, current.child_id) == (
        row["assignee_id"], row["classroom_id"], row["child_id"])


def actions(user, row):
    if row["work_type"] == "event_check":
        return []  # 이관 전 원문 확인은 보이되, 없어진 옛 재점검을 다시 열지는 않는다.
    if row["dispatch_status"] == "open":
        return []
    if row["status"] == "unassigned":
        return ["recheck"] if user.role == "director" and row["source_kind"] != "staff_instruction" else []
    if row["assignee_id"] and row["assignee_id"] != user.id:
        return []
    if row["source_kind"] in ("daily_note_revision", "staff_instruction"):
        return [] if row["confirmed"] else ["confirm"]
    result = ["recheck"] if row["confirmed"] else ["confirm", "recheck"]
    ask = row.get("ask", False)
    # 부탁의 위험이 애매하면(H6) 새 접수에서 다시 가린다. 여기서 먼저 풀게 하면 부탁이 목록에서 사라진다.
    if (user.role == "teacher" and (not row["holds"] or ask and settles(user, row))
            and not row["card_id"] and not row["followup_request_id"] and row["kind"] != "director_report"
            and commands.followup_allowed(row["request_type"], row["work_type"], ask)):
        result.append("create_followup")
    return result


def can_release_risk(user, row):
    if user.role != "teacher" or row["assignee_id"] != user.id or set(row["holds"]) != {"H6"}:
        return False
    if row["request_type"] == row["work_type"]:
        return row["work_type"] in ("consultation", *CARE_REQUEST_TYPES)
    # 문의·민원에 섞인 상담의 위험은 답장 카드에서 접수와 함께 정한다. 새 글이 오거나 답장 카드가 없는 접수면 그 자리가 없다.
    return row.get("ask", False) and (row.get("passed", False) or row["request_type"] not in RECLASSIFY_TYPES)


def settles(user, row):
    """담임의 결정과 함께 풀리는 보류뿐인가요. 근거를 못 찾은 보류(H3)는 답을 보낼 때의 일이라, 이어 갈지 정하는 부탁은 막지 않는다."""
    holds = {code: hold for code, hold in row["holds"].items() if code != "H3" or not row.get("ask", False)}
    return not holds or can_release_risk(user, dict(row, holds=holds))


def confirm_resolves(user, row):
    """지금 확인을 누르면 이 검토가 끝나나요. 확인으로 풀리지 않는 보류가 남으면 아니에요."""
    return "confirm" in actions(user, row) and settles(user, row)


def can_resolve_in_inbox(user, row):
    """받은함의 그 글에서 끝낼 수 있는 답장인가요. 보내기는 같은 카드에 걸린 보류를 모두 보니(cards._lock_items) 여기서도 모두 봐요."""
    card = row.get("card")
    if (not card or not actions(user, row) or row["status"] == "unassigned"
            or row["kind"] not in ("reply_draft", "needs_info")
            or row["work_type"] not in ("inquiry", "complaint", "consultation")
            or card["open"] or not my_turn(user, card["assignee_id"])
            or card["status"] not in ("pending", "in_review", "on_hold")):
        return False
    can_reclassify = (row["request_type"] in RECLASSIFY_TYPES and card["status"] != "on_hold"
                      and row["request_status"] in ("awaiting_review", "escalated"))
    return {*card["holds"]} <= ({"H3", "H6"} if can_reclassify else {"H3"})


def active(row):
    if row["status"] not in ("pending", "in_review", "unassigned", "on_hold") or row["stale"]:
        return False
    if row["holds"]:
        return True
    return not row["confirmed"] and (not row["card_id"] or row["status"] == "on_hold")


def reason_note(row):
    """담당이 사람에게 남긴 확인 이유만 고른다. 보류 코드의 내부 값·답장 초안·상담 기록·보호자 글은 넣지 않는다."""
    payload = row["payload"]
    held = [h.get("reason") for h in row["holds"].values()]
    notes = [h.get("reason") for code, h in row["holds"].items() if code in _NOTED]
    if row["kind"] == "needs_info":
        notes.append(payload.get("reason") or payload.get("text"))
    elif row["kind"] == "reply_draft" and row["purpose"] == "notice":
        notes.append(payload.get("text"))
    elif row["kind"] == "director_report" and row["work_type"] != "event_check":
        # 보류에서 옮겨 온 요지는 코드별 안내가 있으므로, 이미 푼 보류의 것도 다시 내보내지 않는다.
        coded = {*(row.get("hold_reasons") or ()), *held}
        summary = row.get("report_summary") or payload.get("summary") or ""
        notes += [part for part in summary.split(" / ") if part not in coded]
    return mask_sensitive("\n".join(dict.fromkeys(n for n in notes if n))) or None


def view(user, row):
    payload, reply = row["payload"], False
    if row["kind"] == "director_report":
        reason = payload.get("summary") or "보고 확인이 필요해요"
        if row["work_type"] == "event_check":
            reason += " · 장부로 옮기기 전 원문을 확인해 주세요."
        if row["holds"]:
            reason = f"{', '.join(row['holds'])} · {reason}"
    else:
        reason = " / ".join(f"{code} · {h['reason']}" for code, h in row["holds"].items()) or payload.get("reason")
        # 답변 글은 저장할 때 인용한 공식 자료의 전화번호만 남기고 가렸다(review_payload). 정정은 미리 보기처럼 늘 가린다.
        reply = (not reason and row["kind"] == "reply_draft" and row["work_type"] != "correction"
                 and bool(payload.get("text")))
        reason = reason or payload.get("text") or payload.get("summary") or "확인이 필요해요"
    event = None
    if (row["work_type"] == "event_check" and row["kind"] == "director_report") or row["work_type"] == "correction":
        event = dict(document_id=row.get("document_id"), document_title=mask_sensitive(row.get("document_title") or ""),
                     conflicts=mask_nested(row.get("conflicts") or payload.get("conflicts") or []))
    return dict(id=row["id"], version=row["version"], kind=row["kind"],
                reason=mask_sensitive(reason, phones=reply),
                child_name=mask_sensitive(row["child_name"]) if row.get("child_name") else None,
                request_preview=(mask_sensitive(payload.get("text") or "") if row["work_type"] == "correction"
                                 else row.get("request_preview")),
                request_text=(None if row["work_type"] == "correction" else row.get("request_text")), event_check=event,
                target={k: row.get(k) for k in ReviewTarget.model_fields}, allowed_actions=actions(user, row),
                hold_codes=sorted(row["holds"]), risk_level=row.get("risk_level"),
                can_resolve_in_inbox=can_resolve_in_inbox(user, row), confirm_resolves=confirm_resolves(user, row),
                reason_note=reason_note(row))


def page_of(user, rooms, rows, kind, classroom_id, page, size, *, item_view=None):
    matches = [r for r in rows if visible(user, rooms, r) and active(r)
               and (not kind or r["kind"] == kind) and (not classroom_id or r["classroom_id"] == classroom_id)]
    return dict(total=len(matches), page=page, size=size,
                items=[item_view(r) if item_view else view(user, r) for r in matches[(page-1)*size:page*size]])


def validate(user, row, body):
    if body.version != row["version"] or row["stale"]:
        raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=row["version"])
    if not active(row):
        raise ApiError(409, "INVALID_TRANSITION")
    if row["assignee_id"] and row["assignee_id"] != user.id:
        raise ApiError(403, "FORBIDDEN_ROLE")
    if body.action not in actions(user, row):
        raise ApiError(409, "INVALID_TRANSITION")


# 검토안 편집과 사람 결정을 각각 한 판씩 센다. 새 편집판에는 이전 확인을 적용하지 않는다.
# 아이별 마감은 그 아이의 검토만 대체하고, 반 전체 마감은 모든 아이의 검토를 대체한다.
# 담임이 이어 가야 하는 부탁(ask)은 새 글이 이어 받지 않는다. 새 판이 생겨도 담임이 정하거나 보호자가 거둘 때까지 남긴다.
_ASK = f"(r.kind<>'director_report' AND {store.OPEN_ASK})"
_PASSED = """EXISTS (SELECT FROM agent_dispatch n WHERE n.org_id=d.org_id AND n.classroom_id=d.classroom_id
                   AND n.source_kind=d.source_kind AND n.source_id=d.source_id AND n.input_version>d.input_version
                   AND (d.source_kind<>'daily_note' OR n.child_id IS NULL
                        OR n.child_id IS NOT DISTINCT FROM r.child_id))"""
_ROWS = f"""
    SELECT r.*, c.display_name AS child_name, doc.id AS document_id, doc.title AS document_title, ec.conflicts,
           d.evidence_start,d.evidence_end, d.source_kind,d.source_id,d.work_type,d.status AS dispatch_status,d.followup_request_id,
           {_ASK} AS ask,{_PASSED} AS passed,NOT {_ASK} AND {_PASSED} AS stale,
           (SELECT coalesce(jsonb_object_agg(h.code,jsonb_build_object('id',h.id,'reason',h.reason) ORDER BY h.code),
                            '{{}}'::jsonb) FROM agent_holds h
            WHERE h.org_id=r.org_id AND h.dispatch_id=d.id AND h.released_at IS NULL) AS holds,
           ARRAY(SELECT h.reason FROM agent_holds h WHERE h.org_id=r.org_id AND h.dispatch_id=d.id) AS hold_reasons
    FROM agent_reviews r JOIN agent_dispatch d ON (r.org_id,r.dispatch_id)=(d.org_id,d.id)
    LEFT JOIN children c ON (c.org_id,c.id)=(r.org_id,r.child_id)
    LEFT JOIN documents doc ON doc.org_id=d.org_id AND doc.id::text=d.source_id AND d.source_kind='event_check'
    LEFT JOIN LATERAL (SELECT conflicts FROM event_checks
        WHERE org_id=d.org_id AND (classroom_id=d.classroom_id OR classroom_id IS NULL) AND (dispatch_id=d.id OR id::text IN (
            SELECT detail->>'shared_check' FROM events WHERE org_id=d.org_id AND action='checked'
              AND detail->>'dispatch_id'=d.id::text))
        ORDER BY created_at DESC,id DESC LIMIT 1) ec ON true
    WHERE r.org_id=:org AND (r.kind<>'consult_summary' OR r.consultation_note_id IS NOT NULL)
"""


def _cards(conn, org_id, ids):
    """카드의 지금 담당·상태와, 그 카드에 이어진 모든 배정의 풀리지 않은 보류예요."""
    return {row["id"]: row for row in conn.execute(text("""
        SELECT k.id,k.status,k.assignee_id,bool_or(d.status='open') AS open,
               array_remove(array_agg(DISTINCT h.code),NULL) AS holds
        FROM cards k JOIN agent_reviews r ON (r.org_id,r.card_id)=(k.org_id,k.id)
        JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
        LEFT JOIN agent_holds h ON (h.org_id,h.dispatch_id)=(d.org_id,d.id) AND h.released_at IS NULL
        WHERE k.org_id=:org AND k.id=ANY(:ids) GROUP BY k.id
    """), dict(org=org_id, ids=ids)).mappings()} if ids else {}


def _history(conn, user, ids):
    history = {}
    if not ids:
        return history
    for actor, detail in conn.execute(text("""
        SELECT actor_id,detail FROM events WHERE org_id=:org AND actor_type='user' AND action='checked'
          AND detail->>'review_id'=ANY(:ids) AND detail ? 'review_result' ORDER BY id
    """), dict(org=user.org_id, ids=ids)):
        history.setdefault(detail["review_id"], []).append((actor, detail))
    return history


def request_preview(body, start=None, end=None):
    assigned = body[start:end] if start is not None and end is not None else body
    # 가린 뒤 자른다. 자른 뒤 가리면 잘린 번호 조각이 가림 규칙을 비켜 간다.
    return mask_sensitive(assigned.split("\n")[0])[:40]


def request_text(body, start=None, end=None, *, full=False):
    assigned = body[start:end] if start is not None and end is not None else body
    # 알림 확인(notice)처럼 받은함 원문 링크가 없는 검토는 여러 줄까지 모두 가려 보여 준다.
    text = assigned.strip() if full else assigned.split("\n")[0]
    return mask_sensitive(text) or None


def _prepare(row, decisions, req, conn=None, *, with_text=True, teacher_for=None):
    if req and row.get("ask"):  # 아직 접수 전인 부탁이다. 담임이 바뀌면 지금 담임이 이어 간다
        row["assignee_id"] = (teacher_for or commands.homeroom_teacher)(conn, req)
        row["status"] = "pending" if row["assignee_id"] else "unassigned"
    row["request_type"] = req["type"] if req else None
    row["request_status"] = req["status"] if req else None
    row["risk_level"] = req.get("risk_level") if req else None
    row["request_preview"] = request_preview(req["body"], row.get("evidence_start"), row.get("evidence_end")) if req and with_text else None
    row["request_text"] = (request_text(req["body"], row.get("evidence_start"), row.get("evidence_end"),
                                        full=row.get("purpose") == "notice") if req and with_text else None)
    if row["source_kind"] == "request" and not req:
        row["stale"] = True
    if req and (req["classroom_id"] != row["classroom_id"] or req["child_id"] != row["child_id"]
                or (row["work_type"] in (None, req["type"]) and not row.get("ask") and (
                    req["status"] in ("completed", "rejected")
                    or (req["type"] in CARE_REQUEST_TYPES and req["status"] != "received")))):
        row["stale"] = True
    last = decisions[-1][1] if decisions else {}
    row["confirmed"] = last.get("draft_version") == row["version"] and last["review_action"] != "recheck"
    row["version"] += len(decisions)
    return row


def _request(conn, row, lock=False):
    if row["source_kind"] == "request":
        try:
            req = commands.get_request(conn, row["org_id"], UUID(row["source_id"]), lock=lock)
            req["body"] = "\n".join(m["body"] for m in commands.messages(conn, row["org_id"], req["id"]))
            return req
        except LookupError:
            if lock:
                raise ApiError(404, "NOT_FOUND") from None


def listing(user, kind, classroom_id, page, size, *, connection=None, inbox_requests=None, request_rows=None):
    rooms = users.classroom_ids_of(user.id, connection=connection)
    with (nullcontext(connection) if connection is not None else transaction()) as conn:
        rows = conn.execute(text(_ROWS + """
            AND r.status IN ('pending','in_review','unassigned','on_hold')
            AND (:full_reviews OR (d.source_kind='request' AND d.work_type IN ('inquiry','complaint','consultation')
              AND r.kind<>'consult_summary' AND r.purpose NOT IN ('consult_prep','consult_summary')
              AND d.source_id=ANY(CAST(:inbox_requests AS text[]))))
            AND (CAST(:kind AS text) IS NULL OR r.kind=:kind)
            AND (CAST(:room AS uuid) IS NULL OR r.classroom_id=:room)
            AND (:director OR r.classroom_id=ANY(:rooms) OR (r.card_id IS NOT NULL AND r.assignee_id=:user))
            ORDER BY r.created_at DESC,r.id DESC
        """), dict(org=user.org_id, director=user.role == "director", rooms=rooms,
                   user=user.id, kind=kind, room=classroom_id, full_reviews=inbox_requests is None,
                   inbox_requests=inbox_requests or [])).mappings()
        candidates = [r for r in rows if visible(user, rooms, r)
                      and not r["stale"] and (not r["card_id"] or r["holds"] or r["status"] == "on_hold")
                      and _current_target(conn, r)]
        history = _history(conn, user, [str(r["id"]) for r in candidates])
        cards = _cards(conn, user.org_id, [r["card_id"] for r in candidates if r["card_id"]])
        # shortcut: 접수 주인에 여러 ID 조회가 생기면 원본별 단건 조회를 교체한다.
        requests = {}
        request_rows = {str(k): v for k, v in (request_rows or {}).items()}
        teachers = {}

        def teacher_for(conn, req):
            key = req["org_id"], req["classroom_id"]
            if key not in teachers:
                teachers[key] = commands.homeroom_teacher(conn, req)
            return teachers[key]

        def prepare(row):
            key = row["source_kind"], row["source_id"]
            if key not in requests:
                requests[key] = _request(conn, row) if inbox_requests is None else request_rows.get(str(row["source_id"]))
            result = _prepare(dict(row, card=cards.get(row["card_id"])), history.get(str(row["id"]), []), requests[key], conn,
                              with_text=inbox_requests is None, teacher_for=teacher_for if inbox_requests is not None else None)
            if active(result) and row["child_id"] and row["work_type"] == row["purpose"] == "consult_prep":
                try:
                    memo = preparation.private_memo(conn, user.org_id, users.get_user(user.id, conn), UUID(row["source_id"]))
                except (ApiError, PermissionError, LookupError, ValueError):
                    result["stale"] = True
                else:
                    result["report_summary"] = row["payload"].get("summary")
                    result["payload"] = dict(row["payload"], summary=preparation.memo_reason(memo))
            return result

        prepared = map(prepare, candidates)
        if inbox_requests is not None:
            # 받은함에는 권한 결과와 대상만 필요하다. 개인 상담 준비/본문/감사 열람을 만들지 않는다.
            return page_of(user, rooms, prepared, kind, classroom_id, page, size,
                           item_view=lambda r: dict(target={k: r.get(k) for k in ReviewTarget.model_fields},
                                                    allowed_actions=actions(user, r)))
        result = page_of(user, rooms, prepared, kind, classroom_id, page, size)
        children = {r["id"]: r["child_id"] for r in candidates}
        for item in result["items"]:
            if item["reason_note"]:
                names = other_child_names(conn, dict(org_id=user.org_id, child_id=children[item["id"]]))
                item["reason_note"] = mask_child_names(item["reason_note"], names)
        return missing_fields.with_preparation_fields(conn, user, candidates, result)


def _one(conn, user, review_id, lock=False):
    sql = _ROWS + " AND r.id=:id" + (" FOR NO KEY UPDATE OF r" if lock else "")
    row = conn.execute(text(sql), dict(org=user.org_id, id=review_id)).mappings().one_or_none()
    if not row:
        raise ApiError(404, "NOT_FOUND")
    if not (user.role == "teacher" and row["card_id"] is not None and row["assignee_id"] == user.id):
        scope.classroom_in_scope(user, row["classroom_id"], connection=conn)
    if not visible(user, (row["classroom_id"],), row) or not _current_target(conn, row, lock=lock):
        raise ApiError(404, "NOT_FOUND")
    return dict(row)


def _nothing_left(conn, user, req, review_id):
    """이 요청에 열린 카드도, 담임이 아직 안 본 다른 검토도 없나요."""
    if conn.scalar(text("""SELECT EXISTS (SELECT FROM cards WHERE org_id=:org AND request_id=:rid
                             AND status NOT IN ('done','rejected'))"""), dict(org=user.org_id, rid=req["id"])):
        return False
    rows = conn.execute(text(_ROWS + """ AND d.source_kind='request' AND d.source_id=:rid AND r.id<>:id
        AND r.status IN ('pending','in_review','unassigned','on_hold')"""),
        dict(org=user.org_id, rid=str(req["id"]), id=review_id)).mappings().all()
    history = _history(conn, user, [str(row["id"]) for row in rows])
    return not any(active(_prepare(dict(row), history.get(str(row["id"]), []), req, conn)) for row in rows)


def decide(user, review_id, body):
    with transaction() as conn:
        initial = _one(conn, user, review_id)
        req = _request(conn, initial, lock=True)
        item = store.get_dispatch(conn, user.org_id, initial["dispatch_id"], lock=True)
        row = _one(conn, user, review_id, lock=True)
        if not conn.scalar(text("""
            SELECT is_active FROM users WHERE id=:id AND org_id=:org AND role=:role FOR SHARE
        """), dict(id=user.id, org=user.org_id, role=user.role)):
            raise ApiError(403, "FORBIDDEN_ROLE")
        if row["dispatch_id"] != item["id"]:
            raise ApiError(409, "INVALID_TRANSITION")
        decisions = _history(conn, user, [str(review_id)]).get(str(review_id), [])
        for actor, detail in decisions:
            if actor == user.id and detail["review_version"] == body.version and detail["review_action"] == body.action:
                return detail["review_result"]
        draft_version = row["version"]
        validate(user, _prepare(row, decisions, req, conn), body)
        linked = None
        recheck = {}
        if body.action == "create_followup":
            try:
                linked = commands.create_followup(conn, user.org_id, item["id"], confirmed_by=user.id)
            except PermissionError:
                raise ApiError(404, "NOT_FOUND") from None
            for hold in row["holds"].values():
                store.release_hold(conn, user.org_id, UUID(hold["id"]), user.id, reason="confirm")
        elif body.action == "recheck":
            if not store.reopen_dispatch(conn, user.org_id, item["id"]):
                raise ApiError(409, "INVALID_TRANSITION")
        elif settles(user, row):
            for hold in row["holds"].values():
                store.release_hold(conn, user.org_id, UUID(hold["id"]), user.id, reason="confirm")
        result = ReviewResult(id=review_id, version=body.version+1, action=body.action, followup_request_id=linked)
        review_audit.decision(conn, req, user, body, draft_version, result, **recheck)
        if (body.action != "recheck" and req and (req["type"], req["intent"], req["status"]) == ("inquiry", "notice", "awaiting_review")
                and _nothing_left(conn, user, req, review_id)):
            # 답을 바라지 않는 글은 담임이 확인하면 끝난다. 열어 두면 보호자에게 '선생님 확인 중'이 영영 남는다.
            set_status(conn, req, "completed", action="completed", actor_type="user", actor_id=user.id)
        return result
