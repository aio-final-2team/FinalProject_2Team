"""새 자료를 쓰고 있는 자료와 맞춰 보고, 엇갈린 곳을 event_checks에 한 번씩만 남긴다. 자료는 세우지 않는다."""

import logging
from datetime import datetime
from time import monotonic
from uuid import UUID, uuid5

from sqlalchemy import text

from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.core.schedule import today_kst
from app.modules.consultations import ports as checks
from app.modules.documents import calendar, compare_check, event_match
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import RoleResult, WorkItem
from app.modules.requests.events import record

log = logging.getLogger(__name__)
JOB = "doc_compare"
JOBS = ("event_read", JOB)  # 하는 차례. 일정을 읽어야 같은 행사를 묶는다
USABLE = """d.org_id=:org AND d.status='active' AND d.ingest_status='succeeded'
    AND d.source IN ('uploaded','virtual') AND (d.effective_to IS NULL OR d.effective_to>=:today)"""
# 받는 반이 겹치는 자료만 본다. 나중 자료는 자기 차례에 이 자료를 보니 빼고, 이미 돌기 시작한 것만 여기서 본다.
OTHERS = f"""
    SELECT d.id FROM documents d JOIN documents mine ON (mine.id,mine.org_id)=(:doc,d.org_id)
    WHERE {USABLE} AND d.id<>mine.id
      AND ((d.created_at,d.id)<(mine.created_at,mine.id) OR EXISTS (
          SELECT FROM agent_dispatch j WHERE j.org_id=d.org_id AND j.source_kind='doc_compare'
            AND j.source_id=d.id::text AND (j.status<>'open' OR j.lease_until IS NOT NULL)))
      AND (NOT EXISTS (SELECT FROM document_classrooms WHERE document_id=d.id)
        OR NOT EXISTS (SELECT FROM document_classrooms WHERE document_id=mine.id)
        OR EXISTS (SELECT FROM document_classrooms a JOIN document_classrooms b USING (classroom_id)
                   WHERE a.document_id=d.id AND b.document_id=mine.id))
    ORDER BY (SELECT min(a.embedding <=> b.embedding) FROM document_chunks a JOIN document_chunks b
                ON a.embedding_version=b.embedding_version
              WHERE a.document_id=mine.id AND b.document_id=d.id) NULLS LAST,
             d.effective_from DESC NULLS LAST,d.id
"""
DOCUMENTS = """
    SELECT d.id,d.created_at,d.visibility,coalesce(d.display_title,d.title) AS title,d.effective_to AS "end",
        coalesce(d.effective_from,(d.created_at AT TIME ZONE 'Asia/Seoul')::date) AS start,
        ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
              WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) ORDER BY 1) AS room_ids,
        ARRAY(SELECT c.name FROM document_classrooms dc JOIN classrooms c ON (c.id,c.org_id)=(dc.classroom_id,dc.org_id)
              WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) ORDER BY 1) AS rooms
    FROM documents d WHERE d.org_id=:org AND d.id=ANY(CAST(:ids AS uuid[]))
"""


def today():
    return today_kst(clock=datetime)


def state(conn, org, doc):
    """일정 읽기와 맞춰 보기를 합친 상태. 이 기능 전에 올린 자료는 배정이 없어 None이다."""
    found = set(conn.scalars(text("SELECT status FROM agent_dispatch WHERE org_id=:org AND source_kind=ANY(:kinds) AND source_id=:doc"),
                             dict(org=org, kinds=list(JOBS), doc=str(doc))))
    return next((status for status in ("open", "failed", "done") if status in found), None)


def pending(org, doc):
    with transaction() as conn:
        return conn.scalar(text("""
            SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind=:kind AND source_id=:doc AND status='open'
        """), dict(org=org, kind=JOB, doc=str(doc)))


def retry(conn, org, doc):
    """실패한 일부터 다시 연다. 일정 읽기가 실패했으면 그 뒤의 맞춰 보기도 다시 한다. 앞 시도의 큐 작업과 섞이지 않게 번호를 붙인다."""
    rows = conn.execute(text("""
        SELECT id,attempt,status FROM agent_dispatch WHERE org_id=:org AND source_kind=ANY(:kinds) AND source_id=:doc
        ORDER BY array_position(CAST(:kinds AS text[]),source_kind) FOR UPDATE
    """), dict(org=org, kinds=list(JOBS), doc=str(doc))).all()
    first = next((i for i, row in enumerate(rows) if row.status == "failed"), None)
    if first is None or any(row.status == "open" for row in rows):
        return None
    if not all([store.reopen_dispatch(conn, org, row.id) for row in rows[first:]]):
        return None
    return f"{rows[first].id}:{rows[first].attempt+1}"


def materials(conn, org, doc):
    args = dict(org=org, doc=doc, today=today())
    if not conn.scalar(text(f"SELECT 1 FROM documents d WHERE {USABLE} AND d.id=:doc"), args):
        return None
    order = [doc, *conn.scalars(text(OTHERS), args)]
    found = {row["id"]: dict(row, chunks=[]) for row in conn.execute(
        text(DOCUMENTS), dict(org=org, ids=order)).mappings()}
    for chunk in conn.execute(text("""
        SELECT document_id,chunk_index,content FROM document_chunks
        WHERE org_id=:org AND document_id=ANY(CAST(:ids AS uuid[])) ORDER BY document_id,chunk_index
    """), dict(org=org, ids=order)):
        found[chunk.document_id]["chunks"].append((chunk.chunk_index, chunk.content))
    names = conn.scalars(text("SELECT DISTINCT display_name FROM children WHERE org_id=:org"), dict(org=org)).all()
    others = [found[key] for key in order[1:]]
    return dict(new=found[doc], others=others, names=names), event_match.materials(
        conn, org, doc, {d["id"]: d["rooms"] for d in (found[doc], *others)})


def _site(fact):
    return fact["document_id"], fact["chunk"], fact["line"], fact["key"]


def _sides(facts):
    return {side: {f["key"] for f in facts if f["side"] == side} for side in ("new", "old")}


def _same(facts, prior):
    """같은 줄의 같은 값이 하나라도 겹치고 맞선 값도 같으면 같은 엇갈림이다. 앞뒤가 뒤집힌 짝은 뒤집어 돌려준다."""
    if not set(map(_site, facts)) & set(map(_site, prior)):
        return None
    mine, theirs = _sides(facts), _sides(prior)
    if mine["new"] & theirs["new"] and mine["old"] & theirs["old"]:
        return facts
    if mine["new"] & theirs["old"] and mine["old"] & theirs["new"]:
        return [dict(f, side="old" if f["side"] == "new" else "new") for f in facts]
    return None


def place(facts, rows):
    """이미 물은 엇갈림이면 (그 줄, 보탤 원문 줄들), 새로 물을 엇갈림이면 (None, facts). rows는 최근 것부터다."""
    for row in rows:
        turned = _same(facts, row["facts"])
        if turned is None:
            continue
        known = set(map(_site, row["facts"]))
        fresh = [f for f in turned if _site(f) not in known]
        if row["choice"] is None:
            return row, fresh
        # 둘 다 맞다고 했거나 고른 값을 다시 적은 자료면 새로 물을 것이 없다. 진 값을 새로 적은 자료만 다시 묻는다.
        if row["choice"] == "both" or all(f["side"] == row["choice"] for f in fresh):
            return row, []
    return None, facts


def _save(conn, org, dispatch, item, facts, rows):
    row, fresh = place(facts, rows)
    if row:
        if fresh:
            row["facts"] = [*row["facts"], *fresh]
            checks.add_document_lines(conn, row["id"], row["facts"])
        return False
    key = "|".join(sorted(":".join(map(str, _site(f))) for f in facts))
    rows.insert(0, checks.open_document_check(conn, org, dispatch, str(uuid5(org, key)), facts,
                                              dict(what=item["what"], closed=item["closed"])))
    return True


def save(conn, org, dispatch, doc, found):
    """한 원의 저장은 차례로 한다. AI가 보는 사이 바뀌거나 내려간 자료의 줄은 버린다. 새로 생긴 엇갈림을 돌려준다."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), dict(key=f"compare:{org}"))
    ids = {UUID(entry["document_id"]) for item in found for side in ("new", "old") for entry in item[side]}
    usable = set(conn.scalars(text(f"SELECT d.id FROM documents d WHERE {USABLE} AND d.id=ANY(CAST(:ids AS uuid[])) FOR SHARE"),
                              dict(org=org, today=today(), ids=list(ids))))
    documents = {row["id"]: row for row in conn.execute(text(DOCUMENTS), dict(org=org, ids=list(usable))).mappings()}
    order = {str(key): (row["created_at"], key) for key, row in documents.items()}
    locations = {(str(r.document_id), r.chunk_index): r.location for r in conn.execute(text("""
        SELECT document_id,chunk_index,location FROM document_chunks WHERE org_id=:org AND document_id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org, ids=list(usable)))}
    rows = [dict(row) for row in conn.execute(text("""
        SELECT id,facts,choice FROM event_checks WHERE org_id=:org AND classroom_id IS NULL
        ORDER BY created_at DESC,id FOR UPDATE
    """), dict(org=org)).mappings()]
    created = []
    for item in found:
        sides = {side: [e for e in item[side] if e["document_id"] in order] for side in ("new", "old")}
        if not sides["new"] or not sides["old"]:
            continue
        # 나중에 올린 자료가 '새 자료'다. 옛 자료를 다시 맞춰 볼 때는 뒤집힌다.
        if all(order[e["document_id"]] > order[str(doc)] for e in sides["old"]):
            sides = {"new": sides["old"], "old": sides["new"]}
        facts = [dict(e, side=side, location=locations.get((e["document_id"], e["chunk"])))
                 for side in ("new", "old") for e in sides[side]]
        if _save(conn, org, dispatch, item, facts, rows):
            created.append((item, [documents[UUID(f["document_id"])] for f in facts]))
            # 이 자료들로 만들어 둔 답은 어느 쪽 값을 말했는지 모른다. 자료가 바뀔 때처럼 다시 쓰지 않는다.
            conn.execute(text("""
                UPDATE saved_answers SET status='invalidated',invalidated_at=now(),invalidated_reason='document_question'
                WHERE org_id=:org AND status IN ('active','off') AND id IN (
                    SELECT saved_answer_id FROM saved_answer_sources WHERE org_id=:org AND document_id=ANY(CAST(:ids AS uuid[])))
            """), dict(org=org, ids=[f["document_id"] for f in facts]))
    return created


def rooms_to_choose(item, documents):
    """담임이 고를 수 있는 반. 모두 반 자료이고 쉬는 날 이야기가 아닐 때만 겹치는 반이 있다."""
    if item["closed"] or not all(d["room_ids"] for d in documents):
        return set()
    return set.intersection(*(set(d["room_ids"]) for d in documents))


def _notify(conn, org, doc, dispatch, created):
    from app.modules.notifications.notifications import enqueue as notify
    from app.modules.requests.commands import homeroom_teacher

    for item, documents in created:
        title = next(d["title"] for d in documents if d["id"] == doc)
        for room in sorted(rooms_to_choose(item, documents)):
            if teacher := homeroom_teacher(conn, dict(org_id=org, classroom_id=room)):
                notice = record(conn, dict(org_id=org, id=None), "checked", dispatch_id=str(dispatch))
                notify(conn, notice, None, teacher, "needs_info",
                       f"‘{title}’에 다른 자료와 다르게 적힌 곳이 있어요. 자료에서 맞는 쪽을 골라 주세요.",
                       dedupe_key=f"{JOB}:{doc}:{teacher}")


def run(row, claim, *, handoff=False):
    from app.modules.documents.answer import graph_enabled

    org, doc = row["org_id"], UUID(row["source_id"])
    failed = handoff or not graph_enabled()
    data = None
    if not failed:
        with transaction() as conn:
            data = materials(conn, org, doc)
    found, pairs, choices, stats, matched = [], [], [], {}, {}
    try:
        if data:  # DB를 놓고 AI를 기다린다
            data, events = data
            until = monotonic() + 150  # 배정을 쥔 5분 안에 끝낸다. 부르기 하나는 끊겨서 다시 하는 것까지 길어야 138초다.
            with ai_run("document_compare", "reader", org_id=org, target_type="document", target_id=doc):
                pairs = event_match.extract(*events, data["names"], stats=matched, choose=choices)
                found, _ = compare_check.extract(**data, stats=stats, until=until)
                event_match.conflicts(pairs, {d["id"]: d["start"] for d in (data["new"], *data["others"])}, found, choose=choices)
    except Exception as error:  # 업로드와 분리한다. 자료·오류 본문은 기록하지 않는다.
        log.warning("자료 맞춰 보기 실패 document_id=%s error_type=%s", doc, type(error).__name__)
        failed = True
    audit = dict(tool_mode="model", steps_used=len(stats.get("seconds", ())) + len(matched.get("seconds", ())), skipped_documents=stats.get("skipped", 0))
    with transaction() as conn:
        if not failed:
            event_match.link(conn, org, doc, pairs)
            created = save(conn, org, row["id"], doc, found)
            _notify(conn, org, doc, row["id"], created)
            calendar.sync_reminders(conn, org)
        # 같은 트랜잭션에서 선점 번호·기한을 다시 검사한다. 늦은 작업이 남긴 줄도 함께 되돌아간다.
        # 못 맞춰 본 곳이 있으면 찾은 것은 남기고 '다시 맞춰 보기' 할 일도 남긴다.
        finish = store.fail if failed or stats.get("lost") else store.complete
        finish(conn, org, claim, RoleResult(WorkItem(1, JOB), audit=audit))
