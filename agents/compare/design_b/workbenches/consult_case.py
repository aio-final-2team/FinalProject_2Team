"""상담 건(consult_case) 한 개의 키는 사건 번호와 회차예요."""

import json
from datetime import date

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_b import ledger
from agents.compare.design_b.tools import DATE, _matches, _words
from agents.guardrails.sensitive import mask_nested


def _key(event):
    return {"event": event.id, "version": event.version}


def _refresh(conn, key):
    conn.execute(text("""
        UPDATE design_b.cases SET status=(
            SELECT CASE WHEN bool_or(status='pending') THEN 'pending'
                        WHEN bool_or(status='failed') THEN 'failed'
                        WHEN bool_or(status='held') THEN 'held' ELSE 'done' END
            FROM design_b.case_items WHERE event_id=:event AND version=:version
        ), hold_reason=(
            SELECT reason FROM design_b.holds WHERE event_id=:event AND version=:version
              AND actor='consult' ORDER BY id DESC LIMIT 1
        ) WHERE event_id=:event AND version=:version
    """), key)


def _add(conn, key, jobs):
    if jobs:
        conn.execute(text("""
            INSERT INTO design_b.case_items(event_id,version,job) VALUES (:event,:version,:job)
            ON CONFLICT DO NOTHING
        """), [dict(key, job=job) for job in jobs])
    if "correction" in jobs:
        conn.execute(text("""
            UPDATE design_b.case_items i SET evidence_ids=h.evidence_ids
            FROM design_b.case_items h WHERE (i.event_id,i.version)=(h.event_id,h.version)
              AND i.event_id=:event AND i.version=:version AND i.job='correction' AND i.status='pending'
              AND h.job='event_check' AND h.status='held' AND i.evidence_ids='[]'
        """), key)
    _refresh(conn, key)


def open_case(engine, event, jobs, *, scope=None, classification=None):
    """감독이 실행 범위와 분류를 사건에 담거나 별도로 넘겨요. 재배정 때 끝난 항목은 유지해요."""
    scope = scope or getattr(event, "scope", event)
    if not getattr(scope, "classroom_id", None):
        raise ValueError("상담 건을 열려면 감독이 실행 범위(scope)를 넘겨야 해요")
    if classification is None:
        classification = getattr(event, "classifications", getattr(event, "classification", {}))
    jobs = list(dict.fromkeys(jobs))
    intent = classification.get("inquiry", {}).get("intent", getattr(event, "intent", None))
    if jobs == ["inquiry"] and intent == "notice":
        jobs = []
    key = _key(event)
    params = dict(key, room=scope.classroom_id, child=getattr(scope, "child_id", None),
                  parent=getattr(scope, "guardian_id", None))
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO design_b.cases(event_id,version,classroom_id,child_id,guardian_id)
            VALUES (:event,:version,:room,:child,:parent) ON CONFLICT DO NOTHING
        """), params)
        if not conn.scalar(text("""
            SELECT 1 FROM design_b.cases WHERE event_id=:event AND version=:version AND classroom_id=:room
              AND child_id IS NOT DISTINCT FROM (CAST(:child AS uuid))
              AND guardian_id IS NOT DISTINCT FROM (CAST(:parent AS uuid))
        """), params):
            raise PermissionError("상담 건의 대상이 달라요")
        _add(conn, key, jobs)
    return event.id, event.version


def add_item(engine, event, job):
    with engine.begin() as conn:
        _add(conn, _key(event), [job])


def remaining(engine, event):
    with engine.connect() as conn:
        return conn.scalars(text("""
            SELECT job FROM design_b.case_items
            WHERE event_id=:event AND version=:version AND status='pending' ORDER BY job
        """), _key(event)).all()


def close_item(engine, event, job, status, card_id=None, evidence=()):
    """카드 저장 직후 보류할 때에도 기록부(ledger)의 카드와 근거를 보존해요."""
    if status not in {"done", "held", "failed", "skipped"}:
        raise ValueError("종료 상태가 필요해요")
    params = dict(_key(event), job=job, status=status, card=card_id,
                  ids=json.dumps(list(evidence), default=str) if evidence else None)
    with engine.begin() as conn:
        card = conn.scalar(text("""
            UPDATE design_b.case_items SET status=:status, card_id=coalesce(:card,card_id),
                evidence_ids=coalesce(CAST(:ids AS jsonb),evidence_ids),
                reason=(SELECT reason FROM design_b.holds WHERE event_id=:event AND version=:version
                        AND job=:job AND actor='consult' ORDER BY id DESC LIMIT 1)
            WHERE event_id=:event AND version=:version AND job=:job
              AND (status IN ('pending','done') OR status=:status) RETURNING card_id
        """), params)
        if job == "correction" and status == "done" and card:
            conn.execute(text("""
                UPDATE design_b.event_ops SET correction_card=:card WHERE event_id=:event AND version=:version
            """), dict(params, card=card))
        _refresh(conn, params)


def _save_ops(box, result, pending):
    params = dict(_key(box.event), pending=pending, facts=json.dumps(mask_nested(result["facts"])),
                  conflicts=json.dumps(mask_nested(result["conflicts"])), checking=box.job == "event_check")
    with box.engine.begin() as conn:
        inserted = conn.execute(text("""
            INSERT INTO design_b.event_ops(event_id,version,facts,conflicts,pending_correction)
            VALUES (:event,:version,CAST(:facts AS jsonb),CAST(:conflicts AS jsonb),:pending)
            ON CONFLICT DO NOTHING
        """), params)
        if inserted.rowcount:
            return pending
        conn.execute(text("""
            UPDATE design_b.event_ops SET facts=CAST(:facts AS jsonb), conflicts=CAST(:conflicts AS jsonb),
                pending_correction=:pending WHERE event_id=:event AND version=:version
                AND (:checking OR (facts='[]' AND conflicts='[]'))
        """), params)
        return conn.scalar(text("""
            SELECT pending_correction FROM design_b.event_ops WHERE event_id=:event AND version=:version
        """), params)


def _pending_correction(box, query, result):
    """같은 반의 다른 행사나 같은 문서의 다른 회차에 걸린 정정은 제외해요."""
    days = {date.fromisoformat(f["date"]) for f in result["facts"]}
    ids = {f["id"] for f in result["facts"] + result["conflicts"] if "id" in f}
    for card in box._open_cards(corrections_only=True):
        draft = card["draft"]
        message = str(draft.get("text") or "")
        evidence = draft.get("evidence_ids")
        if isinstance(evidence, list) and evidence:
            if not any(i in evidence for i in ids):
                continue
        elif not _matches(_words(query), message):
            continue
        # 기존 정정 초안에는 근거 번호 없이 행사 이름과 날짜만 남은 경우가 있어요.
        written = DATE.findall(message)
        matched = {d for d in days for y, m, day, *_ in written
                   if (int(y or d.year), int(m), int(day)) == (d.year, d.month, d.day)}
        if not written or matched == days or (evidence and matched):
            return card["id"]
    return None


def record_check(box, query, result):
    """점검 업무에만 H1을 걸어요. 정정안을 작성하다가 다시 조회해도 기존 점검 근거를 덮어쓰지 않아요."""
    engine, event = box.engine, box.event
    if box.job not in ("event_check", "correction"):
        return
    open_case(engine, event, [box.job], scope=box.s)
    if box.job not in remaining(engine, event):
        return
    pending = _save_ops(box, result, _pending_correction(box, query, result))
    if box.job != "event_check":
        if pending:
            close_item(engine, event, box.job, "skipped", pending)
        return
    facts = result["facts"]
    stop = holds.date_conflict(result)
    if stop:
        ledger.hold(engine, event, box.trace, box.job, stop.reason, stop.evidence)
        close_item(engine, event, box.job, "held", evidence=stop.evidence)
        if pending is None:
            add_item(engine, event, "correction")
        elif "correction" in remaining(engine, event):
            close_item(engine, event, "correction", "skipped", pending, stop.evidence)
    elif len({f["source"] for f in facts}) > 1:
        dates = sorted({f"{f['date']}({f['weekday']})" for f in facts})
        report = f"{query} {', '.join(dates)} 날짜·요일 일치"
        if len(dates) > 1:
            # 일정표를 우선해 날짜마다 회차 설명을 하나씩 남겨요. 개인 알림장은 인용하지 않아요.
            lines = {f["date"]: f["line"].strip("| -*") for source in ("notice", "schedule")
                     for f in facts if f["source"] == source}
            report += "".join(f"\n{lines[day]}" for day in sorted(lines))
        ledger.save_card(box, "director_report", {"text": report,
                                                   "evidence_ids": list(dict.fromkeys(f["id"] for f in facts))})
        close_item(engine, event, box.job, "done")
