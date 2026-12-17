"""문의·민원 답변과 일정 정정 검토안을 업무별로 기록해요."""

from sqlalchemy import text

from app.core.pii_fields import read_rows
from agents.compare import holds
from agents.graphs.answer import PERSONAL


def answer_context(box, picked):
    """개인 근거가 있으면 작성·검사 때도 조회 범위의 아이를 알 수 있게 해요."""
    if not box.s.guardian_id:
        return {"role": "교직원"}
    who = {"role": "학부모(이 요청을 낸 보호자)"}
    if box.job == "inquiry" and any(c.get("source") in PERSONAL for c in picked):
        rows = read_rows(box._rows("""
            SELECT display_name FROM public.children
            WHERE org_id=:org AND classroom_id=:class AND id=:child
        """), "children")
        if rows:
            who["child"] = rows[0]["display_name"]
    return who


def collect_calendar(box, rows):
    """이번 업무에서 읽은 일정표·통신문만 문서와 같은 조각 번호로 모아요."""
    if box.job not in ("inquiry", "complaint") or not rows:
        return
    titles = {"notice": "가정통신문", "schedule": "일정표"}
    chunks = [dict(chunk_id=r["id"], document_title=titles[r["source"]], content=r["content"], score=1.0)
              for r in rows if r["source"] == "notice" or (not box.complaint and r["source"] == "schedule")]
    box.calendar_sources = [*getattr(box, "calendar_sources", ()), chunks]


def is_notice(box):
    """감독이 검증한 분류를 우선하고, 연결된 기존 문의만 같은 보호자 범위에서 확인해요."""
    if box.job != "inquiry" or tuple(box.event.request_types) != ("inquiry",):
        return False
    fields = box.classification.get("inquiry", {})
    if "intent" in fields:
        return fields["intent"] == "notice"
    return bool(box.s.request_id and box._rows("""
        SELECT 1 FROM design_a.inquiries WHERE id=:request AND org_id=:org AND classroom_id=:class
          AND child_id=:child AND requester_id=:parent AND type='inquiry' AND intent='notice'
    """, request=box.s.request_id))


def _record(box, status, count=0, no_evidence=False, conflict=False):
    with box.engine.begin() as conn:
        inserted = conn.scalar(text("""
            INSERT INTO design_a.reply_tasks
                (event_id,version,job,org_id,classroom_id,child_id,evidence_count,no_evidence,conflict,status)
            VALUES (:event,:version,:job,:org,:class,:child,:count,:missing,:conflict,:status)
            ON CONFLICT DO NOTHING RETURNING true
        """), box.params | box.dispatch.key | dict(job=box.job, count=count, missing=no_evidence,
                                                   conflict=conflict, status=status))
        if inserted and status in ("notice", "already_exists"):
            box.dispatch._mark(conn, box.job, "done")
        return inserted


def skip_notice(box):
    _record(box, "notice")
    return {"skipped": "notice"}


def save_answer(box, draft):
    card = box.dispatch.card(box.job, box.trace, box.s, "reply_draft", draft)
    # 문의와 민원이 한 카드로 묶여도 각 업무의 검사 결과와 보류는 한 번씩 남겨요.
    stop = holds.answer_gap(draft)
    status = "already_exists" if card.get("already_exists") else "done"
    first = _record(box, "held" if stop else status, len(draft["evidence"]), draft["no_evidence"], draft["conflict"])
    if first and stop:
        box.dispatch.hold(box.job, box.trace, stop.reason, stop.evidence)
    return card


def correction(box, check=None):
    if check is None:
        check = box.call("schedule_read", {})
    if not check["conflicts"]:
        return {"skipped": "점검에서 확인된 충돌이 없어요"}
    facts = check["facts"]
    # 알림장에만 있는 날짜의 예보는 정정 문안에도 근거 목록에도 붙이지 않아요.
    public_days = {f["date"] for f in facts if f.get("source") in ("notice", "schedule") and f.get("date")}
    facts = [f for f in facts if f.get("source") != "forecast" or f.get("date") in public_days]
    ids = list(dict.fromkeys(f["id"] for f in [*facts, *check["conflicts"]] if "id" in f))
    if not ids:
        return {"skipped": "행사 점검 근거가 필요해요"}
    if any((c["draft"] or {}).get("purpose") == "correction" for c in box.call("open_cards", {})):
        _record(box, "already_exists", len(ids), conflict=True)
        return {"already_exists": True, "message": "이미 있음"}

    # 일정표만 정정 후보로 인용해요. 아이의 알림장 원문은 공지에 옮기지 않아요.
    schedule = [f for f in facts if f.get("source") == "schedule" and f.get("date")]
    # 같은 행사에 여러 일정이 있으면 충돌한 일정표 행을 먼저 구별해요.
    conflicts = check["conflicts"]
    affected = {ref for c in conflicts for ref in c.get("ids", [])}
    affected.update(c["id"] for c in conflicts if "id" in c)
    schedule = [f for f in schedule if f["id"] in affected] or schedule
    dates = {f["date"] for f in schedule}
    message = "행사 자료의 날짜와 요일이 맞지 않아 원장님 확인 후 정정해 안내드릴게요."
    if len(dates) == 1:
        day = schedule[0]
        message = f"원장님 확인 결과 일정표가 맞으면 행사 일정을 {day['date']}({day['weekday']})로 정정해 안내드릴게요."
        if day.get("line"):
            message += f"\n일정표에 적힌 내용은 “{day['line']}”입니다."
    for fact in facts:
        if fact.get("source") == "forecast":
            message += f"\n{fact['line']}"
    draft = dict(text=message, purpose="correction", evidence_ids=ids)
    card = box.call("write_card", dict(kind="reply_draft", payload=draft))
    if not card.get("already_exists"):
        _record(box, "done", len(ids), conflict=True)
    return card
