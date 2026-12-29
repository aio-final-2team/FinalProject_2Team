"""민감한 아이 정보를 묻는 문의. 코드가 기록을 열어 담임 카드에 싣고 내용은 어느 AI에도 보내지 않는다."""

from datetime import date, timedelta

from sqlalchemy import text

from agents.graphs import answer as writing
from agents.graphs.missed_reads import missed_reads
from app.core.care import care_line
from app.core.constants import CARE_NOTE_CATEGORIES, CARE_REQUEST_TYPES
from app.modules.daily_notes import ports as notes
from app.modules.documents import answer
from app.modules.documents.tools import CHILD_TOOLS, RECORD_DAYS
from app.modules.memories.memories import CURRENT_MEMORY

READERS = {"daily_record": notes.child_records, "daily_note": notes.daily_notes}
TOOLS = {"child_records": "daily_record", "daily_notes": "daily_note", "care": "care_request"}


def opened(sources):
    """접수 AI가 고른 조회의 (자료, 날짜). 비어 있던 조회도 날짜는 남아 있다."""
    found = set()
    for source in sources:
        if source.get("tool") in CHILD_TOOLS and source.get("date"):
            found.add((TOOLS[source["tool"]], date.fromisoformat(source["date"])))
        elif source.get("source") in writing.PERSONAL:
            found.add((source["source"], date.fromisoformat(source[writing.PERSONAL[source["source"]][1]])))
    return found


def care_chunks(conn, scope, sources, days=()):
    """민감하다고 표시되지 않은 항목에서 고른 투약·귀가 조회도 코드 줄로 바꾼다. 묻지 않은 "요청은 없어요"는 쓰지 않는다."""
    days = {day for kind, day in opened(sources) if kind == "care_request"} | set(days)
    return [chunk for day in sorted(days) if 0 <= (scope.today - day).days <= RECORD_DAYS
            for chunk in notes.care(conn, scope.org_id, scope, day)]


def ai_stopped(conn, req):
    """접수 AI가 지금 글의 분류를 하나도 내지 못했나. 그러면 코드가 민감한 것으로 맡았을 뿐 AI가 민감하다고 본 게 아니다."""
    found = conn.scalars(text("""SELECT e.detail->'classification_sources' FROM events e
        JOIN agent_dispatch d ON d.org_id=e.org_id AND d.id=CAST(e.detail->>'dispatch_id' AS uuid)
        WHERE e.org_id=:org AND e.request_id=:rid AND e.action='assigned' AND e.detail ? 'classification_sources'
          AND d.input_version=(SELECT max(input_version) FROM agent_dispatch WHERE org_id=:org AND incident_id=:rid)"""),
        dict(org=req["org_id"], rid=req["id"])).all()
    return bool(found) and not any("ai" in sources.values() for sources in found)


def spoken(days):
    """이어진 날은 묶어 "12월 21일~12월 27일·12월 30일"처럼 쓴다."""
    runs = []
    for day in days:
        if runs and day - runs[-1][-1] == timedelta(days=1):
            runs[-1].append(day)
        else:
            runs.append([day])
    return "·".join("~".join(f"{day.month}월 {day.day}일" for day in dict.fromkeys((run[0], run[-1]))) for run in runs)


def reply(conn, scope, req, kind, one_question, sources):
    """투약·귀가는 상태 줄을 초안에 쓴다. 관찰 기록과 알림장은 담임에게만 보이고 초안은 비워 둔다.
    접수 AI가 날짜를 고르지 않았으면 글을 받은 날을 열고, 그날만 열었다고 담임에게 알린다.

    상태 줄이 물은 것의 전부가 아닐 수 있으면 다 된 초안으로 보이지 않게 담임에게 알린다."""
    picked = opened(sources)
    asked = answer.asked_on(req) or scope.today
    days = sorted({day for _, day in picked} or {asked if 0 <= (scope.today - asked).days <= RECORD_DAYS else scope.today})
    kinds = {name for name, _ in picked} | ({"care_request"} if kind in CARE_REQUEST_TYPES else set(READERS))
    care, none = [], []
    for day in days if "care_request" in kinds else ():
        if kind in CARE_REQUEST_TYPES:
            found = notes.care_answers(conn, scope.org_id, scope, day, kind)
            if not found[0].get("request_id"):  # 요청이 없던 날은 날마다 적지 않고 한 줄로 모은다
                none, empty = [*none, day], found[0]
                continue
        else:
            found = notes.care(conn, scope.org_id, scope, day)
        care += found
    if none:
        care.append(dict(empty, line=care_line(kind, none[0], None, when=spoken(none))))
    rows = [chunk for day in days for name, read in READERS.items() if name in kinds
            for chunk in read(conn, scope.org_id, scope, day)]
    # 담임에게 있다고만 알리면 되니 메모 글은 읽지 않는다.
    memos = conn.scalar(text(f"""SELECT EXISTS (SELECT FROM memories m WHERE m.org_id=:org AND m.child_id=:child
        AND m.kind='care_note' AND m.confirm_status='confirmed' AND m.structured->>'category'=ANY(:kinds) AND {CURRENT_MEMORY})"""),
        dict(org=scope.org_id, child=scope.child_id, kinds=list(CARE_NOTE_CATEGORIES)))
    titles = [*dict.fromkeys(row["title"] for row in rows)]
    if len(titles) > 4:
        titles = [f"{spoken(days)}의 관찰 기록과 알림장"]
    titles += ["보호자가 확인한 돌봄 메모"] if memos else []
    unread = f" 읽지 못한 자료가 있어요: {', '.join(names)}." if (names := missed_reads.get()) else ""
    result = writing.care_result(care)
    result["evidence"] += [writing.personal_entry(row) for row in rows]
    if not care:
        stopped = ai_stopped(conn, req)
        problem = (("AI가 잠시 멈춰서 초안을 못 썼어요. " if stopped else "아이의 민감한 정보일 수 있어 AI가 답을 쓰지 않았어요. ") + (
            "" if picked or stopped else f"어느 날을 물었는지 정하지 못해 {spoken(days)} 기록만 열었어요. ") + (
            f"{', '.join(titles)}에 기록이 있어요. 보고 답을 직접 써 주세요." if titles else
            f"{spoken(days)} 관찰 기록과 알림장이 없어요. 확인한 내용을 직접 써 주세요.") + unread)
        result.update(no_evidence=not titles, check_result={
            "passed": False, "issues": [{"field": "누락" if stopped else "민감정보", "problem": problem}], "attempt": 0})
    elif kind not in CARE_REQUEST_TYPES or not one_question or unread:
        problem = "초안에는 투약·귀가 상태만 있어요. " + (f"{', '.join(titles)}도 보고 " if titles else "") + (
            "나머지 질문에 확인한 내용을 덧붙여 주세요." if kind not in CARE_REQUEST_TYPES else
            "다른 질문이 더 있으면 확인한 내용을 덧붙여 주세요.") + unread
        result["check_result"].update(passed=False, issues=[{"field": writing.LEFT_OUT["field"], "problem": problem}])
    return result
