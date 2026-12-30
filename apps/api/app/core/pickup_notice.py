"""인계자 대조의 현재 판·재시도·표시 계약. 글 뜻은 AI가 읽어요."""
from datetime import datetime, timedelta
import os
from app.core.care import RELATIONS, sort_minute
from app.core.schedule import KST

CHECK = "pickup_person"
READ = "pickup_text_check"
SENT_RELATION = "pickup_relation_submitted"
INPUT_VERSION = 2  # 아이·글쓴이·등록 인계자 맥락을 넣기 전 답과 구분해요.
IDENTITY = ("pickup_guardian_id", "pickup_name", "pickup_relation")
BAD_ANSWER_LIMIT = 3
FAILURE_LIMIT = 8
NOTICE_AFTER_SECONDS = 60
LEASE_SECONDS = 60  # 모델 한 번의 30초 제한보다 길게. 중복 호출·늦게 끝난 옛 실행을 구분해요.
RETRY_SECONDS = 60
MAX_RETRY_SECONDS = 900
SWEEP_BUDGET_SECONDS = 45.0


def enabled():
    return bool(os.getenv("LLM_MODEL_SUPERVISOR"))


def now():
    return datetime.now(KST)


def registered_detail(detail, guardian, *, relation_sent=True):
    result = dict(detail)
    if relation_sent:
        said = (detail.get("pickup_relation") or "").strip()
        result.pop(SENT_RELATION, None)
        if said and said not in (guardian["pickup_relation"], RELATIONS.get(guardian["pickup_relation"])):
            result[SENT_RELATION] = said
    result.update(guardian)
    return result


def token(current):
    day = current.get("care_date")
    last = current.get("last_word")
    return [last.get("message_id") if last else None, str(day) if day else None, *(current.get(k) for k in IDENTITY), current.get("pickup_method") or "person"]


def eligible(current, at):
    day = current.get("care_date")
    return day is not None and day >= at.astimezone(KST).date() and (current.get("pickup_method") == "bus" or any(current.get(k) for k in IDENTITY))


def result_for(detail, current, messages=None):
    result = detail.get(READ) or {}
    if result.get("token") != token(current) or result.get("input_version") != INPUT_VERSION:
        return {}
    # 지금 맥락을 넣어 읽은 답만 써요. 요청 판과 별도로 입력의 판을 남겨요.
    if messages is not None and "message_ids" in result and result["message_ids"] != [m["id"] for m in messages]:
        return {}
    return result


def terminal(result):
    return result.get("state") in ("checked", "unclear", "unreadable") or (
        result.get("failures", 0) >= FAILURE_LIMIT
    ) or ("state" not in result and type(result.get("differs")) is bool)


def stamp(value):
    return datetime.fromisoformat(value) if value else None


def due(result, at):
    later = stamp(result.get("retry_at"))
    return not terminal(result) and (later is None or later <= at)


def retry_at(at, failures):
    return (at + timedelta(seconds=min(MAX_RETRY_SECONDS, RETRY_SECONDS * 2 ** min(failures - 1, 4)))).isoformat()


def order(snapshot):
    row, current, messages, _ = snapshot
    result = result_for(row["care_detail"], current, messages)
    # 새 글은 할 날·시각 순서, 이미 실패한 글은 오래 기다린 순서. 앞의 실패가 뒤를 계속 막지 않아요.
    attempt = stamp(result.get("last_attempt_at")) or datetime.min.replace(tzinfo=KST)
    return attempt, current["care_date"], sort_minute(current.get("pickup_time")) or 0, row["created_at"], str(row["id"])


def decorate(req_type, detail, current, *, created_at=None, at=None, active=True):
    at = at or now()
    notice = None
    if active and req_type == "pickup" and eligible(current, at):
        result = result_for(detail, current)
        submitted = detail.get(SENT_RELATION)
        if submitted or terminal(result) and result.get("differs") is True:
            notice = {"state": "different", "person": result.get("person") if terminal(result) and result.get("differs") else None,
                      "submitted_relation": submitted}
        elif result.get("state") in ("unclear", "unreadable") or result.get("failures", 0) >= FAILURE_LIMIT:
            notice = {"state": "unclear", "person": None, "submitted_relation": None}
        elif not terminal(result) and enabled():
            changes = [e["at"] for e in current.get("field_edits", ()) if set(e.get("fields") or ()) - {"pickup_time"}]
            if current.get("last_word"):
                changes.append(current["last_word"]["sent_at"])
            if current.get("confirmed_at"):
                changes.append(current["confirmed_at"])
            if created_at:
                changes.append(created_at)
            changed_at = max(changes) if changes else at
            if (at - changed_at).total_seconds() >= NOTICE_AFTER_SECONDS:
                notice = {"state": "pending", "person": None, "submitted_relation": None}
    current["pickup_notice"] = notice
    current["care_checks"] = [c for c in current["care_checks"] if c != CHECK] + ([CHECK] if notice else [])
    return current
