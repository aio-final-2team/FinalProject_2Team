"""사람이 고른 정정만 반마다 검토로 남긴다. 원문·초안은 한 event_checks 줄에서 공유한다."""

from datetime import date

from sqlalchemy import text

from app.core.action_cards import day_text
from app.core.db import transaction
from app.modules.cards import commands as cards
from app.modules.consultations import ports as checks
from app.modules.documents import reply_service
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, RoleResult, WorkItem
from app.modules.requests.commands import homeroom_teacher


def values(check):
    """일정표를 고르지 않는다. 사람이 고른 side의 값이 언제나 뒤 값이다."""
    chosen = check["choice"]
    return dict(name=check["conflicts"][0]["what"], **{
        # 문장째 온 값을 이을 때 "받습니다., 필요한"이 되지 않게 끝 마침표와 굵은 글씨 기호를 뺀다.
        key: ", ".join(dict.fromkeys(f["value"].replace("**", "").strip().rstrip(".")
                                     for f in check["facts"] if (f["side"] == chosen) == keep))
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
        teacher = homeroom_teacher(conn, dict(org_id=org_id, classroom_id=room))
        dispatch = store.enqueue_correction(conn, org_id, check_id, ids[0], room, teacher)
        if dispatch:
            created.append(dispatch)
    return created


def changed(conn, user, old, body, event_id):
    """이미 확인해 보호자에게 보인 날을 고칠 때도 선택 기록과 공유 정정을 같은 길로 남긴다."""
    from uuid import uuid5

    dispatch = store.enqueue_document(conn, user.org_id, body["document_id"], "event_read")
    dispatch = dispatch or conn.scalar(text("""
        SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind='event_read' AND source_id=:doc
    """), dict(org=user.org_id, doc=str(body["document_id"])))
    def fact(side, row):
        value = str(row["date"]) + (" ~ " + str(row["end_date"]) if row["end_date"] else "")
        if row["closed"]:
            value += " 휴원"
        return dict(side=side, document_id=str(row["document_id"]), chunk=-1, line=0,
                    quote=value, value=value, key=value, days=[str(row["date"])])
    facts = [fact("old", old), fact("new", body)]
    key = str(uuid5(event_id, str(facts)))  # 표시만 바꾸고 같은 고침의 번호와 날짜 근거는 유지한다.
    years = {day.year for row in (old, body) for day in (row["date"], row["end_date"]) if day}
    basis = date.min if len(years) > 1 else old["date"]
    for item, row in zip(facts, (old, body)):
        value = " ~ ".join(day_text(day, basis).replace("일 (", "일(")
                           for day in (row["date"], row["end_date"]) if day)
        value += " 휴원" if row["closed"] else " 정상 운영" if old["closed"] != body["closed"] else ""
        item.update(quote=value, value=value)
    about = dict(what=body["title"], closed=body["closed"], calendar_edit=True,
                 event_id=str(event_id), **({"occasion": str(old["occasion"])} if old.get("occasion") else {}))
    check = checks.open_document_check(conn, user.org_id, dispatch, key, facts, about)
    checks.choose_document_check(conn, check["id"], "new", user.id)
    enqueue(conn, user.org_id, check["id"], lost=[old])


def _close_dispatches(conn, org, check_ids):
    dispatch_links = conn.execute(text("""
        SELECT DISTINCT d.id AS dispatch_id, e.detail->>'shared_check' AS check_id
        FROM agent_dispatch d
        JOIN events e ON e.org_id=d.org_id AND e.action='checked' AND e.detail->>'dispatch_id'=d.id::text
        WHERE d.org_id=:org AND d.source_kind='event_check' AND d.work_type='correction'
          AND e.detail->>'shared_check'=ANY(CAST(:ids AS text[]))
    """), dict(org=org, ids=[str(cid) for cid in check_ids])).mappings().all()
    dispatch_ids = sorted({r["dispatch_id"] for r in dispatch_links})
    if dispatch_ids:
        conn.execute(text("""
            UPDATE agent_reviews SET status='rejected',version=version+1,updated_at=clock_timestamp()
            WHERE org_id=:org AND dispatch_id=ANY(CAST(:ids AS uuid[]))
              AND status IN ('pending','in_review','unassigned','on_hold')
        """), dict(org=org, ids=dispatch_ids))
        # 선점 중인 워커는 lease를 유지해 run()이 cancelled를 확인하고 빈 결과로 정상 종료하게 둔다.
        conn.execute(text("""
            UPDATE agent_dispatch SET status='done',updated_at=clock_timestamp()
            WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[])) AND status='open' AND lease_until IS NULL
        """), dict(org=org, ids=dispatch_ids))
    return dispatch_ids, {r["dispatch_id"]: r["check_id"] for r in dispatch_links}


def removed(conn, user, event):
    """이미 확인했던 일정을 내리면 같은 일정 번호(occasion)의 미확인 정정만 닫고, 이미 확인(발송)한 반에만 취소 안내를 남긴다."""
    if event["status"] != "confirmed" or not event.get("occasion"):
        return
    from uuid import uuid5

    org = user.org_id
    doc = str(event["document_id"])
    occasion = str(event["occasion"])
    # 같은 행사가 다른 활성 자료에 확인된 상태로 살아 있으면 안내를 닫지 않는다.
    if conn.scalar(text("""
        SELECT EXISTS (
            SELECT FROM org_events e JOIN documents d ON (d.id,d.org_id)=(e.document_id,e.org_id)
            WHERE e.org_id=:org AND e.occasion=:occasion AND e.status='confirmed' AND d.status='active'
        )
    """), dict(org=org, occasion=event["occasion"])):
        return

    matched = conn.execute(text("""
        SELECT c.id,c.facts,c.conflicts,c.choice,c.resolved_at
        FROM event_checks c
        WHERE c.org_id=:org AND c.classroom_id IS NULL AND c.choice IN ('new','old') AND c.resolved_at IS NOT NULL
          AND NOT coalesce((c.conflicts->0->>'cancelled')::boolean,false)
          AND NOT coalesce((c.conflicts->0->>'removed')::boolean,false)
          AND (c.conflicts->0->>'occasion'=:occasion
               OR (c.conflicts->0->'occasions') @> to_jsonb(CAST(:occasion AS text)))
        ORDER BY c.resolved_at DESC,c.id DESC
    """), dict(org=org, occasion=occasion)).mappings().all()
    if not matched:
        return

    matched_ids = [row["id"] for row in matched]
    check_by_id = {str(row["id"]): row for row in matched}
    conn.execute(text("""
        SELECT id FROM event_checks WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[])) FOR UPDATE
    """), dict(org=org, ids=matched_ids)).all()
    conn.execute(text("""
        UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0,cancelled}','true'::jsonb)
        WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org, ids=matched_ids))

    dispatch_ids, check_of_dispatch = _close_dispatches(conn, org, matched_ids)
    room_last_check = {}
    if dispatch_ids:
        reviews = conn.execute(text("""
            SELECT id,dispatch_id,classroom_id FROM agent_reviews
            WHERE org_id=:org AND dispatch_id=ANY(CAST(:ids AS uuid[]))
        """), dict(org=org, ids=dispatch_ids)).mappings().all()
        if reviews:
            review_by_id = {str(r["id"]): r for r in reviews}
            confirmed_events = conn.execute(text("""
                SELECT detail->>'review_id' AS review_id FROM events
                WHERE org_id=:org AND action='checked' AND actor_type='user'
                  AND detail->>'review_action'='confirm' AND detail->>'review_id'=ANY(CAST(:ids AS text[]))
                ORDER BY id ASC
            """), dict(org=org, ids=list(review_by_id))).mappings().all()
            # 여러 번 옮긴 일정은 각 반이 마지막으로 확인해 보호자에게 알린 날짜 기준으로 취소 안내를 만든다.
            for ev in confirmed_events:
                rev = review_by_id.get(ev["review_id"])
                if rev and rev["classroom_id"] is not None:
                    cid = check_of_dispatch.get(rev["dispatch_id"])
                    if cid in check_by_id:
                        room_last_check[rev["classroom_id"]] = check_by_id[cid]

    if not room_last_check:
        return

    dispatch = store.enqueue_document(conn, org, event["document_id"], "event_read")
    dispatch = dispatch or conn.scalar(text("""
        SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind='event_read' AND source_id=:doc
    """), dict(org=org, doc=doc))
    groups = {}
    for room, last_check in room_last_check.items():
        told = values(last_check)["after"]
        was_closed = bool(last_check["conflicts"][0].get("closed"))
        groups.setdefault((told, was_closed), []).append(room)
    for (old_value, was_closed), rooms in groups.items():
        new_value = "일정 취소(정상 운영)" if was_closed else "일정 취소"
        facts = [
            dict(side="old", document_id=doc, chunk=-1, line=0, quote=old_value, value=old_value, key=old_value, days=[]),
            dict(side="new", document_id=doc, chunk=-1, line=0, quote=new_value, value=new_value, key=new_value, days=[]),
        ]
        key = str(uuid5(event["id"], f"removed:{old_value}:{was_closed}:{sorted(str(cid) for cid in matched_ids)}"))
        about = dict(
            what=event["title"],
            closed=False,
            removed=True,
            occasion=occasion,
            event_id=str(event["id"]),
            document_id=doc,
            date=str(event["date"]),
        )
        check = checks.open_document_check(conn, org, dispatch, key, facts, about)
        checks.choose_document_check(conn, check["id"], "new", user.id)
        for room in sorted(rooms):
            teacher = homeroom_teacher(conn, dict(org_id=org, classroom_id=room))
            store.enqueue_correction(conn, org, check["id"], doc, room, teacher)


def reconfirmed(conn, user, body, occasion):
    """내렸던 일정을 달력에 다시 올리면 열려 있던 '일정 취소' 안내를 닫는다."""
    org = user.org_id
    doc = str(body["document_id"])
    rows = conn.execute(text("""
        SELECT c.id FROM event_checks c
        WHERE c.org_id=:org AND c.classroom_id IS NULL AND c.choice IN ('new','old') AND c.resolved_at IS NOT NULL
          AND coalesce((c.conflicts->0->>'removed')::boolean,false)
          AND NOT coalesce((c.conflicts->0->>'cancelled')::boolean,false)
          AND (
              (CAST(:occasion AS text) IS NOT NULL AND c.conflicts->0->>'occasion'=:occasion)
              OR (
                  coalesce(c.conflicts->0->>'document_id', c.facts->0->>'document_id')=:doc
                  AND c.conflicts->0->>'what'=:title
                  AND c.conflicts->0->>'date'=:day
              )
          )
        ORDER BY c.id FOR UPDATE
    """), dict(org=org, occasion=str(occasion) if occasion else None, doc=doc,
               title=body["title"], day=str(body["date"]))).scalars().all()
    if not rows:
        return
    conn.execute(text("""
        UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0,cancelled}','true'::jsonb)
        WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org, ids=rows))
    _close_dispatches(conn, org, rows)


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
        names = conn.scalars(text("SELECT DISTINCT display_name FROM children WHERE org_id=:org"), dict(org=org)).all()
    data = values(check) if check else None
    notice = check["conflicts"][0].get("notice") if check else None
    if data and not notice:  # 모델을 기다리는 동안 DB 연결을 놓는다
        if handoff:
            notice = reply_service.correction_fallback(**data)
        else:
            notice = reply_service.correction_text(**data, names=names)
    with transaction() as conn:
        current = _check(conn, row, lock=True)
        if current and not current["conflicts"][0].get("cancelled") and values(current) == data:
            shared = checks.document_notice(conn, org, current, notice)
            draft = CardDraft("reply_draft", "correction", dict(text=shared, evidence_ids=[]))
            cards.save_review(conn, org, row["id"], draft)
            result = RoleResult(item, cards=(draft,))
        else:
            result = RoleResult(item)
        store.complete(conn, org, claim, result)
