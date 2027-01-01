"""자료끼리 엇갈린 곳을 사람에게 보여 주고 맞는 쪽을 받는다. 값은 고치지 않고 고른 쪽만 남긴다."""

import json

from sqlalchemy import text

from app.core import scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.consultations import ports as checks
from app.modules.documents import calendar, compare_jobs
from app.modules.requests.events import record

ROWS = """
    SELECT c.id,c.facts,c.conflicts,c.choice,c.created_at,c.resolved_by,c.resolved_at FROM event_checks c
    WHERE c.org_id=:org AND c.classroom_id IS NULL
"""


def _live(conn, org, rows):
    """두 쪽 자료가 다 쓰이고 있는 엇갈림만 남긴다. 바뀌거나 내려간 자료의 줄과 달력 수정·취소 정정은 뺀다."""
    rows = [dict(row) for row in rows]
    ids = {f["document_id"] for row in rows for f in row["facts"]}
    documents = {str(d["id"]): d for d in conn.execute(text(
        compare_jobs.DOCUMENTS + " AND " + compare_jobs.USABLE), dict(
        org=org, today=compare_jobs.today(), ids=list(ids))).mappings()} if ids else {}
    kept = []
    for row in rows:
        about = row["conflicts"][0]
        if about.get("removed") or about.get("calendar_edit"):
            continue
        facts = [f for f in row["facts"] if f["document_id"] in documents]
        if {f["side"] for f in facts} == {"new", "old"} and len({f["document_id"] for f in facts}) >= 2:
            kept.append(dict(row, facts=facts, **about,
                             documents=[documents[key] for key in dict.fromkeys(f["document_id"] for f in facts)]))
    return kept


def unsettled(conn, org):
    """아직 고르지 않은 엇갈림. 원 일정은 이 줄에 걸린 행사를 확인 중으로 보인다."""
    return _live(conn, org, conn.execute(text(ROWS + " AND c.choice IS NULL ORDER BY c.created_at,c.id"),
                                         dict(org=org)).mappings())


def settled(conn, org, doc):
    """이 자료가 걸린 엇갈림 가운데 사람이 이미 고른 것. 일정을 다시 읽으면 장부에 다시 옮긴다."""
    return _live(conn, org, _of(conn, org, doc, " AND c.choice IS NOT NULL ORDER BY c.resolved_at"))


def _of(conn, org, doc, more="", **params):
    return conn.execute(text(ROWS + " AND c.facts @> CAST(:has AS jsonb)" + more), dict(
        params, org=org, has=json.dumps([{"document_id": str(doc)}]))).mappings().all()


def _visible(conn, user, row):
    """담임에게는 원 전체 자료와 자기 반 자료의 줄만 보인다. 한쪽이 안 보이면 원장이 맡는다."""
    if user.role == "director":
        return row
    seen = {str(d["id"]) for d in row["documents"] if not d["room_ids"]
            or any(scope._classroom(conn, user, room) for room in d["room_ids"])}
    facts = [f for f in row["facts"] if f["document_id"] in seen]
    return dict(row, facts=facts) if {f["side"] for f in facts} == {"new", "old"} else None


def may_choose(conn, user, row):
    return user.role == "director" or any(scope._classroom(conn, user, room)
                                          for room in compare_jobs.rooms_to_choose(row, row["documents"]))


def _item(conn, user, row, doc):
    titles = {str(d["id"]): d["title"] for d in row["documents"]}
    side = next(f["side"] for f in row["facts"] if f["document_id"] == str(doc))
    mine = next(f for f in row["facts"] if f["document_id"] == str(doc))
    other = next(f for f in row["facts"] if f["side"] != side)
    return dict(id=row["id"], label=row["what"], kind="date" if mine["days"] else "text",
                value=mine["value"], location=mine.get("location") or "", other_document_id=other["document_id"],
                other_document_title=titles[other["document_id"]], other_location=other.get("location") or "",
                other_value=other["value"], side=side, closed=row["closed"], choice=row["choice"],
                can_choose=row["choice"] is None and may_choose(conn, user, row),
                lines=[dict(side=f["side"], document_id=f["document_id"], document_title=titles[f["document_id"]],
                            location=f.get("location") or "", quote=f["quote"], value=f["value"]) for f in row["facts"]])


STATES = {"open": "waiting", "failed": "failed", "done": "done"}


def _lost(row):
    """사람이 맞지 않다고 고른 쪽의 줄. 고른 쪽에도 같은 값이 있으면 맞는 값이라 뺀다."""
    if row["choice"] not in ("new", "old"):
        return []
    kept = {f["key"] for f in row["facts"] if f["side"] == row["choice"]}
    return [f for f in row["facts"] if f["side"] != row["choice"] and f["key"] not in kept]


def reply_lines(row, readable):
    """답 재료에 붙일 (줄의 자리, 사실). 안 골랐으면 양쪽 줄, 골랐으면 맞지 않는 줄이다. readable은 묻는 사람이 볼 수 있는 자료 번호다."""
    if row["choice"] is None:
        return [(f, dict(text=f["quote"], value=f["value"], state="원에 확인 중")) for f in row["facts"]]
    now = next((dict(now=f["quote"], now_chunk_id=f["chunk_id"]) for f in row["facts"] if f["side"] == row["choice"]
                and f["document_id"] in readable and f.get("chunk_id")), {})  # 파일 이름은 인용할 조각이 없어 뺀다
    return [(f, dict(text=f["quote"], value=f["value"], state="바뀜", **now)) for f in _lost(row)]


def annotate(conn, org, rows, *, parent, rooms):
    """답 재료의 조각에 원이 확인 중인 줄과 바뀐 줄을 사실로 붙인다. 묻는 사람이 못 보는 자료의 이름과 값은 넘기지 않는다."""
    if not rows:
        return rows
    lines, rooms = {}, set(map(str, rooms))
    checks = _live(conn, org, conn.execute(
        text(ROWS + " AND c.choice IS DISTINCT FROM 'both'"), dict(org=org)).mappings().all())
    chosen = [f for check in checks for f in check["facts"] if f["side"] == check["choice"]]
    chunks = {(str(c.document_id), c.chunk_index): c.id for c in conn.execute(text("""
        SELECT id,document_id,chunk_index FROM document_chunks WHERE org_id=:org AND document_id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org, ids=list({f["document_id"] for f in chosen})))} if chosen else {}
    for fact in chosen:
        fact["chunk_id"] = chunks.get((fact["document_id"], fact["chunk"]))
    for check in checks:
        readable = {str(d["id"]) for d in check["documents"] if not (parent and d["visibility"] == "staff")
                    and (not d["room_ids"] or rooms & set(map(str, d["room_ids"])))}
        for fact, line in reply_lines(check, readable):
            lines.setdefault(fact["document_id"], []).append((fact["chunk"], line))
    result = []
    for row in rows:  # 자료가 고쳐져 원문에 없는 줄은 붙이지 않는다. -1은 파일 이름이라 그 자료의 모든 조각에 붙는다
        found = [line for chunk, line in lines.get(str(row["document_id"]), ()) if chunk < 0 or line["text"] in row["content"]]
        result.append(dict(row, open_lines=found) if found else row)
    return result


def view(user, doc):
    """자료 응답에 더하는 칸. 학부모에게는 이 자료의 걸린 줄과 바뀐 줄만 보내고 다른 자료 이야기는 하지 않는다."""
    if doc["ingest_status"] != "succeeded" or doc["status"] != "active":
        return dict(comparison=None, checking=[])
    with transaction() as conn:
        rows = _live(conn, user.org_id, _of(conn, user.org_id, doc["id"], " ORDER BY c.created_at,c.id"))
        if user.role == "parent":
            return dict(conflicts=[], comparison=None, checking=[
                dict(index=f["chunk"], line=f["line"], value=f["value"], changed=row["choice"] is not None)
                for row in rows for f in (row["facts"] if row["choice"] is None else _lost(row))
                if f["document_id"] == str(doc["id"]) and f["chunk"] >= 0])  # -1은 파일 이름이다
        shown = [seen for row in rows if (seen := _visible(conn, user, row))]
        return dict(conflicts=[_item(conn, user, row, doc["id"]) for row in shown], checking=[],
                    comparison=STATES.get(compare_jobs.state(conn, user.org_id, doc["id"])))


def counts(conn, user, ids):
    """목록에 보일 '아직 안 고른 엇갈림' 수."""
    result = dict.fromkeys(map(str, ids), 0)
    for row in unsettled(conn, user.org_id):
        for key in {f["document_id"] for f in (_visible(conn, user, row) or {"facts": ()})["facts"]} & set(result):
            result[key] += 1
    return result


def overview(conn, org):
    """원장이 할 일. 담임이 고를 수 있는 반 자료끼리의 엇갈림은 담임 몫이라 뺀다."""
    from app.modules.requests.commands import homeroom_teacher

    tasks = []
    for row in unsettled(conn, org):
        if any(homeroom_teacher(conn, dict(org_id=org, classroom_id=room))
               for room in compare_jobs.rooms_to_choose(row, row["documents"])):
            continue
        # 나중에 올린 자료의 상세에서 고른다
        doc = max((d for d in row["documents"] if any(f["side"] == "new" and f["document_id"] == str(d["id"])
                                                      for f in row["facts"])), key=lambda d: (d["created_at"], d["id"]))
        tasks.append(dict(kind="choose", id=doc["id"], title=doc["title"], what=row["what"]))
    failed = conn.execute(text(f"""
        SELECT d.id,coalesce(d.display_title,d.title) AS title FROM documents d
        JOIN agent_dispatch j ON j.org_id=d.org_id AND j.source_kind=ANY(:kinds) AND j.source_id=d.id::text
        WHERE {compare_jobs.USABLE} GROUP BY d.id HAVING bool_or(j.status='failed') AND NOT bool_or(j.status='open') ORDER BY d.created_at,d.id
    """), dict(org=org, today=compare_jobs.today(), kinds=list(compare_jobs.JOBS))).mappings()
    retries = [dict(kind="retry", what=None, **row) for row in failed]
    # 옛 점검이 아직 열려 있으면, 검토 생성 전 배정도 자료별로 남겨 이관 전에 사라지지 않게 한다.
    legacy = conn.execute(text(f"""
        SELECT DISTINCT d.id,coalesce(d.display_title,d.title) AS title FROM documents d
        JOIN agent_dispatch j ON j.org_id=d.org_id AND j.source_id=d.id::text AND j.source_kind='event_check'
        WHERE {compare_jobs.USABLE} AND (j.work_type IS NULL OR j.work_type='event_check')
          AND (j.status IN ('open','held','failed','escalated') OR EXISTS(
              SELECT FROM agent_reviews r WHERE r.org_id=j.org_id AND r.dispatch_id=j.id
                AND r.status IN ('pending','unassigned','in_review','on_hold')))
        ORDER BY d.id
    """), dict(org=org, today=compare_jobs.today())).mappings()
    return tasks + retries + [dict(kind="retry", what="장부로 옮기기 전 원문을 확인해 주세요", **row)
                              for row in legacy if row["id"] not in {r["id"] for r in retries}]


def resolve(conn, user, doc, row, choice):
    """고른 쪽을 남기고 원 일정에 옮긴다. 원 일정 잠금(calendar.lock)을 쥐고 부른다."""
    by, at = checks.choose_document_check(conn, row["id"], choice, user.id)
    record(conn, dict(org_id=user.org_id, id=None), "checked", actor_type="user", actor_id=user.id,
           compared_document=str(doc), document_check=str(row["id"]), choice=choice)
    lost = calendar.settle(conn, user.org_id, dict(row, choice=choice, resolved_by=by, resolved_at=at))
    from app.modules.documents import correction_jobs
    correction_jobs.enqueue(conn, user.org_id, row["id"], lost=lost)


def choose(user, doc, check_id, choice):
    from app.modules.documents import ingest

    row = ingest.in_scope(user, doc)
    with transaction() as conn:
        calendar.lock(conn, user.org_id)
        found = _of(conn, user.org_id, doc, " AND c.id=:id FOR UPDATE", id=check_id)
        live = _live(conn, user.org_id, found)
        if not found or (live and not _visible(conn, user, live[0])):
            raise ApiError(404, "NOT_FOUND")
        if not live or live[0]["choice"]:  # 자료가 바뀌었거나 다른 사람이 먼저 골랐다
            raise ApiError(409, "INVALID_TRANSITION")
        if not may_choose(conn, user, live[0]):
            raise ApiError(403, "FORBIDDEN_ROLE")
        resolve(conn, user, doc, live[0], choice)
        calendar.sync_reminders(conn, user.org_id)
    return row


def retry(user, doc):
    """맞춰 보지 못한 자료를 다시 맞춰 본다. 이미 끝났거나 도는 중이면 409다."""
    from app.modules.documents.ingest import in_scope

    row = in_scope(user, doc)
    with transaction() as conn:
        job = compare_jobs.retry(conn, user.org_id, doc) if row["status"] == "active" else None
    if not job:
        raise ApiError(409, "INVALID_TRANSITION")
    return row, job
