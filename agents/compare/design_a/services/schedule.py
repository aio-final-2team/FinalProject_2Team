"""일정 담당의 조회 결과를 기록하고, 공통 기준에 따라 검토를 요청해요."""

import json

from sqlalchemy import text


def event_check(box, result, *, query, holds):
    """Toolbox에서 행사를 점검한 직후 호출해요. 다른 업무에서 참고용으로 조회한 결과는 그대로 돌려줘요."""
    if box.job != "event_check":
        return result

    stop = holds.date_conflict(result)
    facts = result["facts"]
    # 예보는 날짜 대조가 끝난 뒤, 이번 업무에서 조회한 행사일 자료만 근거로 붙여요.
    days = {f["date"]: f["weekday"] for f in facts}
    forecasts = {c["forecast_date"]: c for chunks in box.found for c in chunks if c.get("forecast_date") in days}
    if forecasts:
        facts = facts + [dict(source="forecast", id=c["chunk_id"], date=day, weekday=days[day], line=c["content"])
                         for day, c in forecasts.items()]
        result = dict(result, facts=facts)
    with box.engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO design_a.event_checks
                (event_id,version,org_id,classroom_id,child_id,guardian_id,facts,conflicts,held)
            VALUES (:event,:version,:org,:class,:child,:parent,CAST(:facts AS jsonb),
                    CAST(:conflicts AS jsonb),:held)
        """), box.params | box.dispatch.key | dict(facts=json.dumps(facts, default=str),
                                                  conflicts=json.dumps(result["conflicts"], default=str),
                                                  held=stop is not None))

    if stop:
        box.dispatch.hold(box.job, box.trace, stop.reason, stop.evidence)
        if not any((card["draft"] or {}).get("purpose") == "correction" for card in box.open_cards()):
            refs = ", ".join(f"{f['id']} {f['date']}" for f in facts)
            reason = f"{query} {stop.reason}. 근거 {refs}" if refs else f"{query} {stop.reason}"
            box.dispatch.report(box.job, box.trace, reason, needed="correction")
    elif facts:
        dates = ", ".join(f"{day}({weekday})" for day, weekday in days.items())
        message = f"{query} 일정 점검 결과 {dates} 날짜와 요일이 일치해요."
        if len({f["id"] for f in facts if f["source"] != "forecast"}) == 1:
            message = f"{query} 일정은 한 자료에서만 {dates}로 확인돼요."
        if forecasts:
            lines = (f["line"] for f in facts if f["source"] in ("notice", "schedule", "forecast"))
            message += "\n" + "\n".join(dict.fromkeys(lines))
        box.dispatch.card(box.job, box.trace, box.s, "director_report", {
            "text": message,
            "evidence_ids": [f["id"] for f in facts],
        })
    return result


def consult_slots(box, slots, *, holds):
    """신청한 날에 빈 상담 시간이 없으면 보류하지 않고 다른 가능한 날짜를 물어요."""
    if box.job == "consultation" and holds.slots_empty(slots):
        box.dispatch.card(box.job, box.trace, box.s, "needs_info", {
            "text": "요청하신 날짜에는 빈 상담 시간이 없어요. 다른 가능한 날짜를 알려 주세요.",
        })
    return slots
