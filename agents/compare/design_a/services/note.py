"""알림장 마감 입력과 돌봄 요청의 확인 상태를 기록해요."""

from sqlalchemy import text

from agents.compare import holds
from agents.graphs.daily_note import care_lines
from app.core.care import care_view


def start_close(box, payload):
    """작성 전에 마감 회차를 열어요. 준비물 문구 자체는 일정 조회의 증거가 아니에요."""
    children = payload["children"]
    if not payload["activities"].strip():
        payload["activities"] = "\n".join(item["text"] for item in payload["activity_items"] if item["confirmed"])
    stop = holds.empty_close(
        payload["activities"].strip(),
        any(child["memo"].strip() for child in children),
        any(not (r["care"]["cancelled_by_parent"] or r["care"]["rejection"])
            for child in children for r in child["requests"]),
    )
    checked = box.calendar_checked
    with box.engine.begin() as conn:
        opened = conn.scalar(text("""
            INSERT INTO design_a.note_runs
                (event_id,version,org_id,classroom_id,note_date,calendar_checked,empty_inputs)
            VALUES (:event,:version,:org,:class,:today,:checked,:empty)
            ON CONFLICT DO NOTHING RETURNING true
        """), box.params | box.dispatch.key | dict(checked=checked, empty=bool(stop)))
        if checked and not opened:
            conn.execute(text("""
                UPDATE design_a.note_runs SET calendar_checked=true
                WHERE event_id=:event AND version=:version
            """), box.dispatch.key)
    if stop:
        if opened:
            box.dispatch.hold(box.job, box.trace, stop.reason)
        card = box._card("needs_info", {"text": stop.needs_info})
        result = dict(count=0, needs_check=1, held=True)
        if card.get("already_exists"):
            result.update(card, duplicate_count=1)
        return result


def care_review(box, rows):
    """현재 배정된 종류 중 아직 처리되지 않은 요청만 모아 교사가 확인할 카드 한 장을 남겨요."""
    pending = []
    for row in rows:
        if box.s.request_id and str(row["id"]) != str(box.s.request_id):
            continue
        if row["type"] != box.job or row["status"] not in ("received", "assigned"):
            continue
        care = care_view(row["care_history"], row["type"], row["care_detail"])
        if not (care["completed_at"] or care["cancelled_by_parent"] or care["rejection"]):
            pending.append(dict(request_id=str(row["id"]), type=row["type"], text=row["body"], care=care))
    if pending:
        label = "투약" if box.job == "medication" else "귀가"
        details = "\n".join(box._mask(line["value"]) for line in care_lines(pending))
        box._card("needs_info", {"purpose": box.job, "text": f"{label} 요청 확인 대기\n{details}",
                                 "evidence": [{"request_id": r["request_id"]} for r in pending]})
