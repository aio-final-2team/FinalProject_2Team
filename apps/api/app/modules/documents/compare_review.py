"""자료끼리 엇갈린 곳을 사람에게 보여 주고 맞는 쪽을 받는다. 값은 고치지 않고 고른 쪽만 남긴다."""

import json
from uuid import uuid4

from sqlalchemy import text

from app.core import config, scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.consultations import ports as checks
from app.modules.documents import compare_jobs
from app.modules.requests.events import record

ROWS = """
    SELECT c.id,c.facts,c.conflicts,c.choice,c.created_at FROM event_checks c
    WHERE c.org_id=:org AND c.classroom_id IS NULL
"""


def _live(conn, org, rows):
    """두 쪽 자료가 다 쓰이고 있는 엇갈림만 남긴다. 바뀌거나 내려간 자료의 줄은 뺀다."""
    rows = [dict(row) for row in rows]
    ids = {f["document_id"] for row in rows for f in row["facts"]}
    documents = {str(d["id"]): d for d in conn.execute(text(
        compare_jobs.DOCUMENTS + " AND " + compare_jobs.USABLE), dict(
        org=org, today=compare_jobs.today(), ids=list(ids))).mappings()} if ids else {}
    kept = []
    for row in rows:
        facts = [f for f in row["facts"] if f["document_id"] in documents]
        if {f["side"] for f in facts} == {"new", "old"}:
            kept.append(dict(row, facts=facts, **row["conflicts"][0],
                             documents=[documents[key] for key in dict.fromkeys(f["document_id"] for f in facts)]))
    return kept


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


def _can_choose(conn, user, row):
    return user.role == "director" or any(scope._classroom(conn, user, room)
                                          for room in compare_jobs.rooms_to_choose(row, row["documents"]))


def _item(conn, user, row, doc):
    titles = {str(d["id"]): d["title"] for d in row["documents"]}
    side = next(f["side"] for f in row["facts"] if f["document_id"] == str(doc))
    mine = next(f for f in row["facts"] if f["document_id"] == str(doc))
    other = next(f for f in row["facts"] if f["side"] != side)
    return dict(id=row["id"], label=row["what"], kind="date" if mine["days"] else "text",
                value=mine["value"], location=mine["location"], other_document_id=other["document_id"],
                other_document_title=titles[other["document_id"]], other_location=other["location"],
                other_value=other["value"], side=side, closed=row["closed"], choice=row["choice"],
                can_choose=row["choice"] is None and _can_choose(conn, user, row),
                lines=[dict(side=f["side"], document_id=f["document_id"], document_title=titles[f["document_id"]],
                            location=f["location"], quote=f["quote"], value=f["value"]) for f in row["facts"]])


STATES = {"open": "waiting", "failed": "failed", "done": "done"}


def view(user, doc):
    """자료 응답에 더하는 칸. 학부모에게는 이 자료의 걸린 줄만 보내고 다른 자료 이야기는 하지 않는다."""
    if doc["ingest_status"] != "succeeded" or doc["status"] != "active":
        return dict(comparison=None, checking=[])
    with transaction() as conn:
        rows = _live(conn, user.org_id, _of(conn, user.org_id, doc["id"], " ORDER BY c.created_at,c.id"))
        if user.role == "parent":
            return dict(conflicts=[], comparison=None, checking=[
                dict(index=f["chunk"], line=f["line"], value=f["value"]) for row in rows if row["choice"] is None
                for f in row["facts"] if f["document_id"] == str(doc["id"]) and f["chunk"] >= 0])  # -1은 파일 이름이다
        shown = [seen for row in rows if (seen := _visible(conn, user, row))]
        return dict(conflicts=[_item(conn, user, row, doc["id"]) for row in shown], checking=[],
                    comparison=STATES.get(compare_jobs.state(conn, user.org_id, doc["id"])))


def counts(conn, user, ids):
    """목록에 보일 '아직 안 고른 엇갈림' 수."""
    rows = conn.execute(text(ROWS + " AND c.choice IS NULL"), dict(org=user.org_id)).mappings().all()
    result = dict.fromkeys(map(str, ids), 0)
    for row in _live(conn, user.org_id, rows):
        for key in {f["document_id"] for f in (_visible(conn, user, row) or {"facts": ()})["facts"]} & set(result):
            result[key] += 1
    return result


def overview(conn, org):
    """원장이 할 일. 담임이 고를 수 있는 반 자료끼리의 엇갈림은 담임 몫이라 뺀다."""
    from app.modules.requests.commands import homeroom_teacher

    tasks = []
    for row in _live(conn, org, conn.execute(text(ROWS + " AND c.choice IS NULL ORDER BY c.created_at,c.id"),
                                             dict(org=org)).mappings().all()):
        if any(homeroom_teacher(conn, dict(org_id=org, classroom_id=room))
               for room in compare_jobs.rooms_to_choose(row, row["documents"])):
            continue
        # 나중에 올린 자료의 상세에서 고른다
        doc = max((d for d in row["documents"] if any(f["side"] == "new" and f["document_id"] == str(d["id"])
                                                      for f in row["facts"])), key=lambda d: (d["created_at"], d["id"]))
        tasks.append(dict(kind="choose", id=doc["id"], title=doc["title"], what=row["what"]))
    failed = conn.execute(text(f"""
        SELECT d.id,coalesce(d.display_title,d.title) AS title FROM documents d
        JOIN agent_dispatch j ON j.org_id=d.org_id AND j.source_kind='doc_compare' AND j.source_id=d.id::text
        WHERE {compare_jobs.USABLE} AND j.status='failed' ORDER BY d.created_at,d.id
    """), dict(org=org, today=compare_jobs.today())).mappings()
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


def choose(user, doc, check_id, choice):
    from app.modules.documents import ingest
    from app.modules.documents.calendar import sync_reminders

    row = ingest.in_scope(user, doc)
    with transaction() as conn:
        found = _of(conn, user.org_id, doc, " AND c.id=:id FOR UPDATE", id=check_id)
        live = _live(conn, user.org_id, found)
        if not found or (live and not _visible(conn, user, live[0])):
            raise ApiError(404, "NOT_FOUND")
        if not live or live[0]["choice"]:  # 자료가 바뀌었거나 다른 사람이 먼저 골랐다
            raise ApiError(409, "INVALID_TRANSITION")
        if not _can_choose(conn, user, live[0]):
            raise ApiError(403, "FORBIDDEN_ROLE")
        checks.choose_document_check(conn, check_id, choice, user.id)
        from app.modules.documents import correction_jobs
        correction_jobs.enqueue(conn, user.org_id, check_id)
        record(conn, dict(org_id=user.org_id, id=None), "checked", actor_type="user", actor_id=user.id,
               compared_document=str(doc), document_check=str(check_id), choice=choice)
        if config.settings.agent_design == "a" and choice != "both":
            # 고른 날로 교사 알림을 다시 맞춘다. 없는 번호를 주면 쓰고 있는 자료 전부를 읽는다.
            sync_reminders(conn, user.org_id, ingest._others(conn, dict(org_id=user.org_id, id=uuid4()), None))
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
