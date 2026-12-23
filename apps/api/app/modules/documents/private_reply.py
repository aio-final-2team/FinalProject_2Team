"""민감한 아이 정보를 묻는 문의. 코드가 기록을 열어 담임 카드에 싣고 내용은 어느 AI에도 보내지 않는다."""

from agents.graphs import answer as writing
from app.core.constants import CARE_NOTE_CATEGORIES, CARE_REQUEST_TYPES
from app.modules.daily_notes import ports as notes
from app.modules.documents import answer
from app.modules.documents.tools import CHILD_TOOLS, DAYS_BEFORE
from app.modules.memories.memories import load_child_notes

READERS = {"daily_record": notes.child_records, "daily_note": notes.daily_notes}
TOOLS = {"child_records": "daily_record", "daily_notes": "daily_note", "care": "care_request"}


def opened(sources):
    """접수 AI가 고른 조회의 (자료, 날짜). 비어 있던 조회도 날짜는 남아 있다."""
    from datetime import date

    found = set()
    for source in sources:
        if source.get("tool") in CHILD_TOOLS and source.get("date"):
            found.add((TOOLS[source["tool"]], date.fromisoformat(source["date"])))
        elif source.get("source") in writing.PERSONAL:
            found.add((source["source"], date.fromisoformat(source[writing.PERSONAL[source["source"]][1]])))
    return found


def care_chunks(conn, scope, sources, days=()):
    """민감하다고 표시되지 않은 항목에서 고른 투약·귀가 조회도 코드 줄로 바꾼다."""
    days = {day for kind, day in opened(sources) if kind == "care_request"} | set(days)
    return [chunk for day in sorted(days) if 0 <= (scope.today - day).days <= DAYS_BEFORE
            for chunk in notes.care_answers(conn, scope.org_id, scope, day)]


def reply(conn, scope, req, kind, sources):
    """투약·귀가는 상태 줄을 초안에 쓴다. 관찰 기록과 알림장은 담임에게만 보이고 초안은 비워 둔다."""
    picked = opened(sources)
    asked = answer.asked_on(req) or scope.today
    days = sorted({day for _, day in picked} or {asked if 0 <= (scope.today - asked).days <= DAYS_BEFORE else scope.today})
    kinds = {name for name, _ in picked} | ({"care_request"} if kind in CARE_REQUEST_TYPES else set(READERS))
    care = [chunk for day in days if "care_request" in kinds for chunk in notes.care_answers(
        conn, scope.org_id, scope, day, kind if kind in CARE_REQUEST_TYPES else None)]
    rows = [chunk for day in days for name, read in READERS.items() if name in kinds
            for chunk in read(conn, scope.org_id, scope, day)]
    memos = [m for m in load_child_notes(conn, scope.org_id, scope.child_id, scope.guardian_id)
             if m.get("category") in CARE_NOTE_CATEGORIES]
    titles = [*dict.fromkeys(row["title"] for row in rows), *(["보호자가 확인한 돌봄 메모"] if memos else [])]
    result = writing.care_result(care)
    result["evidence"] += [writing.personal_entry(row) for row in rows]
    if not care:
        when = "·".join(f"{day.month}월 {day.day}일" for day in days)
        problem = ("아이의 민감한 정보라 AI가 답을 쓰지 않았어요. " + (
            f"{', '.join(titles)}에 기록이 있어요. 보고 답을 직접 써 주세요." if titles else
            f"{when} 관찰 기록과 알림장이 없어요. 확인한 내용을 직접 써 주세요."))
        result.update(no_evidence=not titles, check_result={
            "passed": False, "issues": [{"field": "민감정보", "problem": problem}], "attempt": 0})
    parts = [f"{row['title']}\n{row['quote']}" for row in rows]
    if memos:
        parts.append(titles[-1] + "\n" + "\n".join(f"{m['category']}: {m['content']}" for m in memos))
    if parts:
        result["teacher_note"] = "\n\n".join(parts)
    return result
