"""사건별 실행 기록부(ledger)예요. 저장에 성공한 초안과 보류만 기록에 반영해요."""

import json

from sqlalchemy import text

from agents.guardrails.sensitive import mask_nested, mask_sensitive


def dispatch(engine, event, actor, job, source=None, reason=None, *, reported=False):
    """실제 배정이 중복되면 False예요. 보고만 받은 단계는 배정을 선점하지 않아요."""
    with engine.begin() as conn:
        return conn.scalar(text("""
            INSERT INTO design_b.dispatches(event_id,version,actor,job,source,reason,status)
            VALUES (:event,:version,:actor,:job,:source,:reason,:status)
            ON CONFLICT DO NOTHING RETURNING id
        """), dict(event=event.id, version=event.version, actor=actor, job=job, source=source,
                   reason=mask_sensitive(reason) if reason else None, status="reported" if reported else "pending")) is not None


def hold(engine, event, trace, job, reason, evidence=()):
    reason = mask_sensitive(reason)
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO design_b.holds(event_id,version,actor,job,reason,evidence)
            VALUES (:event,:version,:actor,:job,:reason,CAST(:evidence AS jsonb))
        """), dict(event=event.id, version=event.version, actor=trace.actor, job=job, reason=reason,
                   evidence=json.dumps(mask_nested(list(evidence)), default=str)))
    trace.holds.append({"event_id": event.id, "reason": reason})


def save_card(box, kind, draft, child=None, *, verified=False):
    s, event = box.s, box.event
    draft = mask_nested(json.loads(json.dumps(draft, default=str)))
    card = dict(event_id=event.id, kind=kind, status="pending", version=event.version, request_id=s.request_id,
                classroom_id=s.classroom_id, child_id=child or s.child_id, draft=draft)
    purpose = draft.get("purpose")
    params = {**card, "org": s.org_id, "guardian": s.guardian_id, "now": s.now, "job": box.job,
              "purpose": purpose if isinstance(purpose, str) else None, "draft": json.dumps(draft)}
    with box.engine.begin() as conn:
        key = conn.scalar(text("""
            INSERT INTO design_b.cards(org_id,event_id,version,kind,request_id,classroom_id,child_id,guardian_id,
                                       draft,created_at,updated_at)
            VALUES (:org,:event_id,:version,:kind,:request_id,:classroom_id,:child_id,:guardian,
                    CAST(:draft AS jsonb),:now,:now)
            ON CONFLICT DO NOTHING RETURNING id
        """), params)
        if key is None:
            saved = conn.execute(text("""
                SELECT draft,request_id::text FROM design_b.cards WHERE org_id=:org AND event_id=:event_id
                  AND version=:version AND kind=:kind AND classroom_id=:classroom_id
                  AND child_id IS NOT DISTINCT FROM (CAST(:child_id AS uuid))
                  AND purpose IS NOT DISTINCT FROM (CAST(:purpose AS text))
                  AND guardian_id IS NOT DISTINCT FROM (CAST(:guardian AS uuid))
            """), params).mappings().one()
            return card | dict(saved)
        ids = draft.get("evidence_ids", [])
        ids = [v for v in ids if type(v) in (int, str)] if isinstance(ids, list) else []
        if verified:
            for rank, item in enumerate(draft["evidence"], 1):
                ids.extend(item[k] for k in ("chunk_id", "note_id", "record_id", "request_id") if item.get(k))
                if (item.get("chunk_id") or 0) > 0:
                    conn.execute(text("""
                        INSERT INTO design_b.card_evidence(card_id,org_id,chunk_id,rank,score,quote,created_at)
                        SELECT :card,:org,id,:rank,:score,:quote,:now FROM design_b.document_chunks
                        WHERE org_id=:org AND id=:chunk_id
                    """), {**params, **item, "card": key, "rank": rank})
        if box.trace.actor == "consult":
            conn.execute(text("""
                UPDATE design_b.case_items i SET card_id=:card,
                    evidence_ids=CASE WHEN i.evidence_ids='[]' THEN CAST(:ids AS jsonb) ELSE i.evidence_ids END,
                    status=CASE WHEN i.status='pending' THEN 'done' ELSE i.status END
                FROM design_b.cases c WHERE (i.event_id,i.version)=(c.event_id,c.version)
                  AND i.event_id=:event_id AND i.version=:version AND i.job=:job AND i.status IN ('pending','held')
                  AND c.classroom_id=:classroom_id AND c.child_id IS NOT DISTINCT FROM (CAST(:child_id AS uuid))
                  AND c.guardian_id IS NOT DISTINCT FROM (CAST(:guardian AS uuid))
            """), {**params, "card": key, "ids": json.dumps(ids)})
    box.trace.cards.append(card)
    return card
