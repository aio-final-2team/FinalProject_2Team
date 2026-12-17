"""상담 답변·예약·정정 카드를 알맞은 상담 건 항목에 연결해요."""

from app.core.pii_fields import read_rows
from agents.compare import holds
from agents.compare.design_b import ledger, queries
from agents.guardrails.sensitive import mask_nested
from app.modules.documents import search

from .consult_case import close_item


def partial_documents(box, doc_type, parts):
    """모든 낱말을 담은 조각이 없을 때 같은 범위에서 낱말 일치 점수로만 다시 찾아요."""
    words = search.terms(" ".join(parts))
    matches = []
    for row in queries.chunks(box, [doc_type]):
        location = row["location"] or ""
        score = search.score(words, row["document_title"], location, row["content"])
        if score:
            matches.append(dict(chunk_id=row["id"], document_title=row["document_title"], content=row["content"],
                                location=location or "본문", effective_from=row["effective_from"], score=score))
    return sorted(matches, key=lambda r: -r["score"])[:8]


def answer_context(box):
    if not box.s.guardian_id:
        return {"role": "교직원"}
    rows = read_rows(box._rows("SELECT display_name FROM public.children WHERE org_id=:org AND classroom_id=:class AND id=:child"), "children")
    return {"role": "학부모(이 요청을 낸 보호자)", "child": rows[0]["display_name"] if rows else None}


def _prep_schedule(box, draft):
    """조회한 당일 확정 일정만 준비 메모에 출처와 함께 표시해요."""
    bookings = getattr(box, "prep_bookings", {})
    if not bookings or not isinstance(draft.get("text"), str):
        return draft
    ids = draft.get("evidence_ids")
    ids = [i for i in ids if type(i) in (int, str)] if isinstance(ids, list) else []
    ids = list(dict.fromkeys(mask_nested([*ids, *bookings])))
    times = [t for t in bookings.values() if t not in draft["text"]]
    header = f"오늘 예정된 상담 시간은 {', '.join(times)}입니다.\n" if times else ""
    return {**draft, "text": header + draft["text"], "evidence_ids": ids}


def _correction(box):
    """모델이 보낸 문안과 번호 대신 이번 회차에서 대조한 자료만 써요."""
    rows = box._rows("""
        SELECT o.facts,o.conflicts FROM design_b.event_ops o
        JOIN design_b.cases c USING(event_id,version)
        JOIN design_b.case_items i USING(event_id,version)
        WHERE o.event_id=:event AND o.version=:version AND i.job='correction' AND i.status='pending'
          AND o.pending_correction IS NULL AND o.correction_card IS NULL AND c.classroom_id=:class
          AND c.child_id IS NOT DISTINCT FROM (CAST(:child AS uuid))
          AND c.guardian_id IS NOT DISTINCT FROM (CAST(:parent AS uuid))
    """, event=box.event.id, version=box.event.version)
    if not rows or not (stop := holds.date_conflict(rows[0])):
        raise ValueError("새 정정이 필요한 행사 점검 결과가 없어요")
    ids = list(dict.fromkeys((*stop.evidence, *(c["id"] for c in rows[0]["conflicts"] if "id" in c))))
    if not ids:
        raise ValueError("행사 점검 근거가 필요해요")
    facts = rows[0]["facts"]
    schedule = [f for f in facts if f.get("source") == "schedule" and f.get("date")]
    if len({f["date"] for f in schedule}) == 1:
        day = min(schedule, key=lambda f: len(f.get("line", "")))
        line = day.get("line", "").strip("| -*")
        when = day["date"] + (f"({day['weekday']})" if day.get("weekday") else "")
        message = f"원장 확인 후 일정표에 따라 행사 일정을 {when}로 정정해 안내드리겠습니다."
        if line and not any(c.get("kind") == "weekday" and c.get("id") == day["id"] for c in rows[0]["conflicts"]):
            message += f"\n일정표 발췌 — {line}"
    else:
        message = "행사 자료의 날짜와 요일이 맞지 않아 원장님 확인 후 정정해 안내드릴게요."
    return {"purpose": "correction", "text": message, "evidence_ids": ids}


def save_card(box, kind, draft, *, verified=False):
    """기록부(ledger)에 실제 저장된 카드 ID와 인용을 그대로 넘겨요. 다시 호출해도 보류를 중복 기록하지 않아요."""
    if box.job == "correction":
        kind, draft, verified = "reply_draft", _correction(box), False
    elif box.job == "consult_prep" and kind == "director_report":
        draft = _prep_schedule(box, draft)
    elif verified and {"inquiry", "complaint"} <= set(box.event.request_types):
        draft = {**draft, "purpose": box.job}
    count = len(box.trace.cards)
    card = ledger.save_card(box, kind, draft, verified=verified)
    if len(box.trace.cards) == count:
        return card
    stop = holds.answer_gap(card["draft"]) if verified else None
    if stop:
        ledger.hold(box.engine, box.event, box.trace, box.job, stop.reason, stop.evidence)
    # 상담 건 없이 도구만 호출한 경우에는 연결할 항목이 없어요.
    item = next((i for i in box.case_status()["items"] if i["job"] == box.job), None)
    if item and item["card_id"]:
        close_item(box.engine, box.event, box.job, "held" if stop else "done", item["card_id"], item["evidence_ids"])
    return card


def check_slots(box):
    if box.job == "consultation" and holds.slots_empty(box.candidates):
        save_card(box, "needs_info", {"text": "요청하신 날짜에는 빈 상담 시간이 없어요. 다른 가능한 날짜를 알려 주세요."})
