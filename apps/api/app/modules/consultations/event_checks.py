"""행사 날짜를 대조한다. 같은 원·반·행사의 첫 충돌만 정정 업무를 요청한다."""

import json
from dataclasses import replace
from typing import NamedTuple
from uuid import UUID, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.compare.design_a.ports import DATE, event_check as compare_dates
from agents.guardrails.injection import suspicious_chunk
from app.core import users
from app.modules.consultations import audit
from app.modules.documents import ports
from app.modules.documents.conflicts import normalize_label
from app.modules.documents.tools import checked_query
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Claim, Incident
from app.modules.orchestration.scope import build_scope
from app.modules.requests.events import record


def _key(value):
    key = checked_query(normalize_label(checked_query(value)))
    if suspicious_chunk(key):
        raise ValueError("행사 이름을 확인해 주세요")
    return key


def _assigned_incident(conn, incident, dispatch):
    """원 전체 공지의 업로더만 전달된 경우 배정에서 실행 담당을 복구한다."""
    scope, org = incident.scope, incident.org_id
    if (incident.source_kind != "event_check" or scope.teacher_id or scope.guardian_id or scope.child_id
            or scope.actor_id == dispatch["teacher_id"]):
        return incident
    doc = ports.document_row(conn, org, incident.source_id)
    if not doc or doc["classroom_ids"] or doc["uploaded_by"] != scope.actor_id:
        return incident
    uploader = users.get_user(scope.actor_id, conn)
    if not uploader or uploader.role != "teacher" or not uploader.is_active or uploader.org_id != org:
        return incident
    actor = dispatch["teacher_id"] or conn.scalar(text("""
        SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
    """), dict(org=org))
    return replace(incident, scope=replace(scope, actor_id=actor, teacher_id=dispatch["teacher_id"]))


def _target(conn, org, incident, event_key):
    scope = incident.scope
    actor = users.get_user(scope.actor_id, conn)
    if (org != incident.org_id or incident.request_type or scope.guardian_id or not actor
            or actor.role not in ("teacher", "director") or not isinstance(incident.source_id, UUID)
            or incident.source_kind not in ("event_check", "daily_note")
            or (incident.source_kind == "event_check" and incident.incident_id != uuid5(
                incident.source_id, str(scope.classroom_id)))):
        raise PermissionError("반별 행사 점검 사건이 필요해요")
    build_scope(conn, org, actor, classroom_id=scope.classroom_id, child_id=scope.child_id)
    return dict(org=org, room=scope.classroom_id, key=_key(event_key), version=incident.input_version)


def _event_name(key):
    name, separator, occurrence = key.rpartition(" · ")
    return name if separator and occurrence.endswith("회") and occurrence[:-1].isdecimal() else key


def _open(conn, params, facts, conflicts):
    # 회차 번호는 앞에 일정이 끼면 바뀐다. 잠금과 미결 식별은 행사명·날짜로 고정한다.
    name = _event_name(params["key"])
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:name,0))"),
                 dict(name=f"event:{params['org']}:{params['room']}:{name}"))
    rows = conn.execute(text("""
        SELECT * FROM event_checks WHERE org_id=:org AND classroom_id=:room
          AND (event_key=:name OR starts_with(event_key,:prefix))
          AND has_conflict AND resolved_at IS NULL ORDER BY source_version,id FOR UPDATE
    """), dict(params, name=name, prefix=f"{name} · ")).mappings()
    days = {f["date"] for f in facts}
    invalid = {c["date_text"] for c in conflicts if c.get("date_text")}
    for row in rows:
        if _event_name(row["event_key"]) != name:
            continue
        prior_days = {f["date"] for f in row["facts"]}
        prior_invalid = {c["date_text"] for c in row["conflicts"] if c.get("date_text")}
        # 회차 표시가 없는 행사는 이름이 곧 식별자라 같은 이름의 새 판이 같은 정정을 이어받는다.
        if (days & prior_days or invalid & prior_invalid or row["event_key"] == params["key"] == name
                or (not days and not prior_days and not prior_invalid and row["event_key"] == params["key"])):
            return row
    return None


def _insert(conn, params, dispatch_id, facts, conflicts):
    return conn.scalar(text("""
        INSERT INTO event_checks(org_id, classroom_id, event_key, dispatch_id, facts, conflicts, source_version)
        VALUES (:org,:room,:key,:dispatch,CAST(:facts AS jsonb),CAST(:conflicts AS jsonb),:version) RETURNING id
    """), dict(params, dispatch=dispatch_id, facts=json.dumps(facts), conflicts=json.dumps(conflicts)))


class CalendarEvent(NamedTuple):
    key: str
    rows: list[dict]


def compare_calendar(rows, key, today):
    result = compare_dates(rows, key, today)
    # 원문 줄은 저장하지 않는다. 날짜 오류도 회차 이름 대신 같은 날짜 문자열로 잇는다.
    for conflict in result["conflicts"]:
        if conflict["kind"] == "invalid_date" and (match := DATE.search(conflict["line"])):
            conflict["date_text"] = match.group()
    dates = sorted({f["date"] for f in result["facts"]})
    # 서로 대응하는 일정과 통신문은 날짜 간격과 관계없이 사람에게 확인한다.
    if (dates and any(r.get("date_disagreement") for r in rows)
            and not any(c["kind"] == "date" for c in result["conflicts"])):
        result["conflicts"].append(dict(kind="date", dates=dates, ids=[f["id"] for f in result["facts"]]))
    return result


def _asked_already(conn, org, doc, key, rows, result):
    """자료 맞춰 보기와 일정 읽기가 이미 사람에게 물은 날짜는 여기서 또 묻지 않는다. 남은 근거는 이 자료의 날짜만 둔다.
    같은 두 날로 엇갈린 다른 행사까지 빼지 않게, 물은 줄이나 이름에 이 행사 이름이 그대로 있는 것만 본다."""
    source = {r["id"]: str(r["document_id"]) for r in rows}
    name, asked = "".join(_event_name(key).split()), []
    for facts, conflicts in conn.execute(text("""
        SELECT facts,conflicts FROM event_checks WHERE org_id=:org AND classroom_id IS NULL AND facts @> CAST(:has AS jsonb)
    """), dict(org=org, has=json.dumps([{"document_id": str(doc)}]))):
        if name in "".join("".join([conflicts[0]["what"], *(f["quote"] for f in facts)]).split()):
            pair = {side: {(f["document_id"], day) for f in facts if f["side"] == side for day in f["days"]}
                    for side in ("new", "old")}
            both = {day for _, day in pair["new"]} & {day for _, day in pair["old"]}
            asked.append({side: {site for site in sites if site[1] not in both} for side, sites in pair.items()})

    waiting = ports.unread_lines(conn, org)

    def known(conflict):
        if conflict["kind"] != "date":
            return conflict["line"] in waiting
        written = {(source[f["id"]], f["date"]) for f in result["facts"] if f["date"] in conflict["dates"]}
        return any(written & pair["new"] and written & pair["old"] for pair in asked)

    left = [c for c in result["conflicts"] if not known(c)]
    if len(left) < len(result["conflicts"]):
        result["conflicts"] = left
        if not left:
            result["facts"] = [f for f in result["facts"] if source[f["id"]] == str(doc)]


def pending_check(conn, org_id, classroom_id, dispatch_id):
    """첫 충돌과 그 정정을 재사용한 후속 판 모두 같은 미결 한 건을 가리킨다."""
    return conn.execute(text("""
        SELECT id,event_key,source_version FROM event_checks
        WHERE org_id=:org AND classroom_id=:room AND has_conflict AND resolved_at IS NULL
          AND (dispatch_id=:dispatch OR id::text IN (
              SELECT detail->>'shared_check' FROM events WHERE org_id=:org AND action='checked'
                AND detail->>'dispatch_id'=CAST(:dispatch AS text)))
    """), dict(org=org_id, room=classroom_id, dispatch=dispatch_id)).one_or_none()


def _held_item(conn, incident):
    # 일반 점검에서 같은 미결을 재사용했던 항목만 찾는다. 배정 잠금은 저장소가 맡는다.
    return conn.execute(text("""
        SELECT (detail->>'dispatch_id')::uuid, (detail->>'shared_check')::uuid
        FROM events WHERE org_id=:org AND action='checked' AND detail->>'event_incident'=:incident
          AND detail->>'event_version'=:version AND detail ? 'shared_check' ORDER BY id DESC LIMIT 1
    """), dict(org=incident.org_id, incident=str(incident.incident_id), version=str(incident.input_version))).first()


def event_inputs(conn: Connection, incident: Incident, claim: Claim | None, event_key: str | CalendarEvent, *,
                 confirmed_by: UUID | None = None, pending_id: UUID | None = None) -> dict:
    """선점한 분류 행으로 미결 자리를 먼저 확보한다. 문서 배정은 같은 반에서 일괄 조회한 행사별 근거를 쓰고,
    원장 확인은 원문을 다시 읽는다. 감독의 항목 저장 때 실제 배정에 연결한다."""
    org, scope = incident.org_id, incident.scope
    calendar = event_key if isinstance(event_key, CalendarEvent) else None
    if confirmed_by is not None and not conn.scalar(text("""
        SELECT id FROM users WHERE id=:actor AND org_id=:org AND role='director' AND is_active FOR SHARE
    """), dict(actor=confirmed_by, org=org)):
        raise PermissionError("원장 확인이 필요해요")
    if claim is None:
        if (confirmed_by is None or incident.source_kind != "event_check"
                or not (held := _held_item(conn, incident))):
            raise ValueError("원장이 재점검할 보류 항목이 필요해요")
        dispatch_id, pending_id = held
    else:
        dispatch_id = claim.dispatch_id
    root = store.get_dispatch(conn, org, dispatch_id, lock=True)
    if (root["source_id"] != str(incident.source_id) or root["incident_id"] != incident.incident_id
            or root["child_id"] != scope.child_id or root["classroom_id"] != scope.classroom_id
            or root["input_version"] != incident.input_version
            or root["source_kind"] != incident.source_kind or root["work_type"] not in (None, "event_check")):
        raise PermissionError("배정과 문서판이 달라요")
    if claim is None:
        if root["work_type"] != "event_check" or root["status"] != "held" or root["lease_until"]:
            raise ValueError("재점검할 수 있는 보류 항목이 아니에요")
    elif (root["status"] != "open" or root["attempt"] != claim.attempt or not root["lease_until"]
          or root["lease_until"] <= conn.scalar(text("SELECT clock_timestamp()"))):
        raise ValueError("유효한 행사 점검 선점이 필요해요")
    incident = _assigned_incident(conn, incident, root)
    scope = incident.scope
    params = _target(conn, org, incident, calendar.key if calendar else event_key)
    key = params["key"]
    rows = calendar.rows if calendar and confirmed_by is None else ports.event_lines(conn, org, scope, "event_check", key)
    # shortcut: 공용 날짜 대조 함수가 분리될 때까지 시험판의 순수 함수만 사용한다.
    result = compare_calendar(rows, key, scope.today)
    if incident.source_kind == "event_check":
        _asked_already(conn, org, incident.source_id, key, rows, result)
    pending = _open(conn, params, **result)
    if pending_id is not None and (not pending or pending["id"] != pending_id):
        if claim is None:
            raise ValueError("재점검할 미결 정정이 달라요")
        confirmed_by = None
    retry = False
    if pending and confirmed_by is None:
        # 최초 보고 도중 중단된 분류는 항목에 연결되기 전까지 같은 정정을 이어서 처리한다.
        owner = store.get_dispatch(conn, org, pending["dispatch_id"])
        retry = (owner["seq"] is None and owner["incident_id"] == incident.incident_id
                 and pending["source_version"] == incident.input_version)
        if not calendar:
            return dict(event_key=key, facts=pending["facts"], conflicts=pending["conflicts"],
                        correction_pending=not retry)
    if not pending and (prior := _saved(conn, params, dispatch_id)):
        return dict(event_key=key, facts=prior["facts"], conflicts=prior["conflicts"], correction_pending=False)
    if pending and confirmed_by is None and not result["conflicts"]:
        result["conflicts"] = pending["conflicts"]
    refs = {r["id"] for r in rows if r["document_id"] == incident.source_id}
    evidence = [*result["facts"], *result["conflicts"]]
    if not evidence or (incident.source_kind == "event_check" and not any(f.get("id") in refs for f in evidence)):
        raise ValueError("현재 원문에서 해당 행사 날짜를 찾지 못했어요")
    for fact in evidence:
        fact.pop("line", None)
    if confirmed_by is not None:
        if (not pending or incident.source_kind != "event_check" or pending["source_version"] >= incident.input_version
                or any(f.get("id") in refs for f in pending["facts"] + pending["conflicts"])):
            raise ValueError("미결 정정 이후의 새 원문이 필요해요")
        if result["facts"] and not result["conflicts"]:
            audit.resolve(conn, pending["id"], confirmed_by)
            pending = None
    if not pending:
        # 원장 확인으로 닫는 행과 새 판의 근거도 한 트랜잭션으로 남긴다.
        _insert(conn, params, dispatch_id, **result)
    return dict(event_key=key, **result, correction_pending=pending is not None and not retry)


def review_payload(key, data):
    if not data:
        return dict(summary=f"{key} 행사 날짜를 확인해 주세요.".strip())
    facts = data["facts"]
    dates = ", ".join(dict.fromkeys(f"{f['date']}({f['weekday']})" for f in facts))
    reason = "날짜·요일 충돌" if data["conflicts"] else "행사 일정"
    ids = dict.fromkeys(f["id"] for f in facts + data["conflicts"] if "id" in f)
    return dict(event_key=key, summary=f"{key} {reason} {dates}".strip(), evidence_ids=list(ids))


def _saved(conn, params, dispatch_id):
    return conn.execute(text("""
        SELECT * FROM event_checks WHERE org_id=:org AND classroom_id=:room AND dispatch_id=:dispatch
          AND event_key=:key AND source_version=:version
    """), dict(params, dispatch=dispatch_id)).mappings().one_or_none()


def event_check(conn: Connection, org_id: UUID, dispatch_id: UUID, event_key: str, facts: list[dict],
                conflicts: list[dict], source_version: int) -> UUID:
    """04의 저장 단계. 이미 정정 중이면 같은 ID를 돌려주고 이번 항목의 H1은 그대로 둔다."""
    item = store.get_dispatch(conn, org_id, dispatch_id, lock=True)
    if item["work_type"] != "event_check" or item["input_version"] != source_version:
        raise PermissionError("행사 점검 배정과 판을 확인해 주세요")
    params = dict(org=org_id, room=item["classroom_id"], key=_key(event_key), version=source_version)
    pending = _open(conn, params, facts, conflicts)
    if pending and not conflicts:
        raise ValueError("정정 중인 행사는 안내할 수 없어요")
    saved = _saved(conn, params, dispatch_id)
    if saved:
        if saved["facts"] != facts or saved["conflicts"] != conflicts:
            raise ValueError("점검 근거가 달라요")
        return saved["id"]
    if pending:
        owner = store.get_dispatch(conn, org_id, pending["dispatch_id"])
        if owner["incident_id"] != item["incident_id"] or pending["source_version"] != source_version:
            if not pending_check(conn, org_id, item["classroom_id"], dispatch_id):
                record(conn, dict(org_id=org_id, id=None), "checked", dispatch_id=str(dispatch_id),
                       shared_check=str(pending["id"]), event_incident=str(item["incident_id"]),
                       event_version=source_version)
            return pending["id"]
    # 분류 배정의 근거를 해당 항목으로 옮긴다. 같은 반의 다른 문서나 모델이 준 원문은 저장하지 않는다.
    rows = conn.execute(text("""
        SELECT id,dispatch_id,facts,conflicts FROM event_checks
        WHERE org_id=:org AND classroom_id=:room AND event_key=:key AND source_version=:version
          AND resolved_at IS NULL
    """), params).mappings()
    for row in rows:
        owner = store.get_dispatch(conn, org_id, row["dispatch_id"])
        if (owner["incident_id"] == item["incident_id"] and owner["seq"] is None
                and row["facts"] == facts and row["conflicts"] == conflicts):
            conn.execute(text("UPDATE event_checks SET dispatch_id=:dispatch WHERE id=:id"),
                         dict(dispatch=dispatch_id, id=row["id"]))
            return row["id"]
    raise ValueError("배정과 원문 점검 결과가 달라요")


def schedule_read(conn: Connection, org_id: UUID, incident: Incident, event_key: str) -> dict:
    """답변은 같은 사건·문서판의 해당 행사 근거만 읽는다. 과거 H1 기록도 그대로 보존한다."""
    params = _target(conn, org_id, incident, event_key)
    rows = conn.execute(text("""
        SELECT dispatch_id,facts,conflicts,has_conflict AS held FROM event_checks
        WHERE org_id=:org AND classroom_id=:room AND event_key=:key AND source_version=:version
    """), params).mappings()
    for row in rows:
        owner = store.get_dispatch(conn, org_id, row["dispatch_id"])
        if (owner["incident_id"] == incident.incident_id and owner["child_id"] == incident.scope.child_id
                and owner["source_kind"] == incident.source_kind and owner["source_id"] == str(incident.source_id)):
            return dict(facts=row["facts"], conflicts=row["conflicts"], held=row["held"])
    return dict(facts=[], conflicts=[], held=False)
