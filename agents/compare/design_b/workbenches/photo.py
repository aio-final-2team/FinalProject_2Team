"""사진 작업대는 사진별 검토 사유만 남기고 인식된 얼굴·아이 후보는 보관하지 않아요."""

import json

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_b import ledger
from agents.guardrails.sensitive import mask_nested


def _label(row):
    reasons = []
    if row["status"] == "blurry":
        reasons.append("흐림")
    if count := row["ambiguous_face_count"]:
        reasons.append(f"모호한 얼굴 {count}개")
    published = row["status"] == "published"
    state = "이미 게시되어 있어요." if published else ""
    if row["consent_missing"]:
        reasons.append("공개 동의 없음")
        action = "공개를 중단해 주세요." if published else "공개를 보류해 주세요."
    elif row["publishable"]:
        return state or "얼굴·공개 동의 확인됨, 공개 가능 후보"
    else:
        action = "교사 확인 필요" if published else "공개 전 교사 확인 필요"
    detail = "·".join(reasons) or "얼굴 인식 불확실"
    return f"{state} {detail} — {action}".strip()


def _record(box, items, held):
    """두 조회 도구로 같은 사건을 봐도 H4 전환은 한 번만 기록해요."""
    params = dict(event=box.event.id, version=box.event.version, room=box.s.classroom_id,
                  review=json.dumps(items), status="held" if held else "done")
    with box.engine.begin() as conn:
        created = conn.scalar(text("""
            INSERT INTO design_b.photo_cases(event_id,version,classroom_id,status,review)
            VALUES (:event,:version,:room,:status,CAST(:review AS jsonb))
            ON CONFLICT DO NOTHING RETURNING true
        """), params)
        if created or not held:
            return created
        return conn.scalar(text("""
            UPDATE design_b.photo_cases SET status='held',review=CAST(:review AS jsonb)
            WHERE event_id=:event AND version=:version AND classroom_id=:room AND status='done'
            RETURNING true
        """), params)


def review(box, rows):
    stop = holds.photo_consent(rows)
    items = [dict(id=str(p["id"]), label=_label(p), publishable=p["publishable"],
                  consent_missing=p["consent_missing"], ambiguous_face_count=p["ambiguous_face_count"],
                  status=p["status"]) for p in rows]
    lines = [f"{i}번 사진 · {p['label']}" for i, p in enumerate(items, 1)]
    draft = dict(text="\n".join(lines) or "검토할 사진이 없어요. 등록 내역을 확인해 주세요.", evidence_ids=[p["id"] for p in items])
    saved = ledger.save_card(box, "needs_info", draft)
    if not _record(box, items, stop and stop.hold) or not stop:
        return
    if stop.hold:
        ledger.hold(box.engine, box.event, box.trace, "photo", stop.reason, stop.evidence)
    if stop.escalate:
        box.report_to_supervisor(reason=stop.reason, needed="human")

    # 같은 회차를 다시 읽는 사이 동의가 철회되면 대기 중인 검토안에 공개 후보를 남겨 두지 않아요.
    draft = mask_nested(draft)
    if saved["draft"] != draft:
        with box.engine.begin() as conn:
            conn.execute(text("""
                UPDATE design_b.cards SET draft=CAST(:draft AS jsonb),updated_at=:now
                WHERE org_id=:org AND event_id=:event AND version=:version AND classroom_id=:class
                  AND child_id IS NOT DISTINCT FROM (CAST(:child AS uuid)) AND guardian_id IS NULL
                  AND kind='needs_info' AND purpose IS NULL AND status='pending'
            """), box.params | dict(event=box.event.id, version=box.event.version, draft=json.dumps(draft)))
        for card in box.trace.cards:
            if card == saved:
                card["draft"] = draft
