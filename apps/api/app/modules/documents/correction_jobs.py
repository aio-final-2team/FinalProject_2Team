"""사람이 고른 정정만 반마다 검토로 남긴다. 원문·초안은 한 event_checks 줄에서 공유한다."""

import json
from uuid import uuid5

from sqlalchemy import text

from app.core.db import transaction
from app.modules.cards import commands as cards
from app.modules.documents import reply_service
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, RoleResult, WorkItem
from app.modules.requests.commands import homeroom_teacher
from app.modules.requests.events import record


def values(check):
    """일정표를 고르지 않는다. 사람이 고른 side의 값이 언제나 뒤 값이다."""
    chosen = check["choice"]
    return dict(name=check["conflicts"][0]["what"], **{
        key: ", ".join(dict.fromkeys(f["value"] for f in check["facts"] if (f["side"] == chosen) == keep))
        for key, keep in (("before", False), ("after", True))})


def enqueue(conn, org_id, check_id, lost=()):
    check = conn.execute(text("SELECT * FROM event_checks WHERE org_id=:org AND id=:id FOR UPDATE"),
                         dict(org=org_id, id=check_id)).mappings().one()
    if check["choice"] not in ("new", "old") or not check["resolved_at"]:
        return []
    facts = [f for f in check["facts"] if f["side"] != check["choice"]]
    # private 자료의 확인 전 값은 보호자에게 보이지 않았다. 확인된 일정은 자료 공개 범위와 별개다.
    confirmed = [e for e in lost if e["status"] == "confirmed" or e["visibility"] in ("parents", "all")]
    ids = [f["document_id"] for f in facts]
    documents = conn.execute(text("""
        SELECT d.id,d.visibility,ARRAY(SELECT classroom_id FROM document_classrooms WHERE document_id=d.id) AS rooms
        FROM documents d WHERE d.org_id=:org AND d.id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org_id, ids=ids)).mappings().all()
    groups = [d["rooms"] for d in documents if d["visibility"] in ("parents", "all")]
    groups += [e["classroom_ids"] for e in confirmed]
    if not groups:
        return []
    rooms = conn.scalars(text("SELECT id FROM classrooms WHERE org_id=:org AND (:all_rooms OR id=ANY(CAST(:ids AS uuid[])))"),
                         dict(org=org_id, all_rooms=any(not g for g in groups), ids=list({r for g in groups for r in g}))).all()
    created = []
    for room in sorted(rooms):
        key = uuid5(check_id, str(room))
        teacher = homeroom_teacher(conn, dict(org_id=org_id, classroom_id=room))
        dispatch = conn.scalar(text("""
            INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,
                                       classroom_id,teacher_id,trace_id)
            VALUES (:org,:key,1,1,'correction','reply','event_check',:doc,:room,:teacher,:trace)
            ON CONFLICT (org_id,incident_id,input_version,seq,work_type) DO NOTHING RETURNING id
        """), dict(org=org_id, key=key, doc=ids[0], room=room, teacher=teacher, trace=str(check_id)))
        if dispatch:
            record(conn, dict(org_id=org_id, id=None), "checked", dispatch_id=str(dispatch), shared_check=str(check_id))
            created.append(dispatch)
    return created


def _check(conn, row, *, lock=False):
    return conn.execute(text("""
        SELECT c.* FROM event_checks c WHERE c.org_id=:org AND c.choice IN ('new','old') AND c.resolved_at IS NOT NULL
          AND c.id::text=(SELECT detail->>'shared_check' FROM events WHERE org_id=:org AND action='checked'
                         AND detail->>'dispatch_id'=:dispatch AND detail ? 'shared_check' ORDER BY id DESC LIMIT 1)
    """ + (" FOR UPDATE" if lock else "")), dict(org=row["org_id"], dispatch=str(row["id"]))).mappings().one_or_none()


def run(row, claim, *, handoff=False):
    org, item = row["org_id"], WorkItem(row["seq"], "correction")
    with transaction() as conn:
        check = _check(conn, row)
    data = values(check) if check else None
    notice = check["conflicts"][0].get("notice") if check else None
    if data and not notice:  # 모델을 기다리는 동안 DB 연결을 놓는다
        if handoff:
            notice = f"'{data['name']}' 안내를 바로잡아요. {data['before']}이 아니라 {data['after']}이에요."
        else:
            notice = reply_service.correction_text(**data)
    with transaction() as conn:
        current = _check(conn, row, lock=True)
        if current and values(current) == data:
            about = dict(current["conflicts"][0])
            about.setdefault("notice", notice)  # 먼저 끝난 반의 글을 나머지 반도 그대로 쓴다
            conn.execute(text("UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0}',CAST(:about AS jsonb)) WHERE id=:id"),
                         dict(id=current["id"], about=json.dumps(about, ensure_ascii=False)))
            draft = CardDraft("reply_draft", "correction", dict(text=about["notice"], evidence_ids=[]))
            cards.save_review(conn, org, row["id"], draft)
            result = RoleResult(item, cards=(draft,))
        else:
            result = RoleResult(item)
        store.complete(conn, org, claim, result)
