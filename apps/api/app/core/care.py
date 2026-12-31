"""T46 초안의 확인 상태와 알림장 표시. 투약 수치·인계자 신원은 추측하지 않아요."""

from copy import deepcopy
from datetime import datetime, time
import json
import re
from uuid import uuid4

from agents.graphs.daily_note import care_lines, source_request_ids
from agents.guardrails.sensitive import mask_sensitive
from app.core.errors import ApiError
from app.core.medication_format import medication_problem
from app.core.request_rules import OPEN_CARE_STATUSES
from app.core.constants import CARE_REQUEST_TYPES, MEDICATION_FIELDS

RESULT_DONE = {"medication": "투약 완료 처리했어요", "pickup": "귀가 요청을 완료 처리했어요"}


def sort_minute(value):
    """시각 칸 전체가 시계 표기일 때만 정렬해요. 자유 문장의 일부를 시각으로 쓰지 않아요."""
    value = (value or "").strip()
    clock = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])(?::[0-5][0-9])?", value)
    if clock:
        return int(clock[1]) * 60 + int(clock[2])
    clock = re.fullmatch(r"(오전|오후)?\s*([0-9]{1,2})시(?:\s*(?:([0-9]{1,2})분|(반)))?", value)
    if not clock:
        return None
    period, hour, minute, half = clock.groups()
    h, m = int(hour), 30 if half else int(minute or 0)
    if m > 59 or not (1 <= h <= 12 if period else 12 <= h <= 23):
        return None
    if period:
        h = h % 12 + (12 if period == "오후" else 0)
    return h * 60 + m


def request_intent(req_type, intent):
    """감독 AI의 알림/부탁 분류(#408). 투약·귀가는 분류를 거치지 않고 늘 부탁이에요(지혜님 결정)."""
    return "ask" if req_type in CARE_REQUEST_TYPES else intent


def care_now():
    from app.core.schedule import KST
    return datetime.now(KST)


def medication_actual_at(care, value, actual_date=None):
    """선택한 시각은 이 요청의 할 날에 속해요. 미래 투약을 이미 했다고 남기지 않아요."""
    if not value:
        return None
    from app.core.schedule import KST
    day = care.get("care_date")
    if day is None:
        raise ApiError(422, "VALIDATION_FAILED", "실제로 약을 먹인 날짜를 먼저 확인해 주세요.", field="care_date")
    if actual_date is None or actual_date != day:
        raise ApiError(422, "VALIDATION_FAILED", "화면에서 본 투약 날짜와 요청 날짜를 다시 확인해 주세요. 날짜가 바뀌었으면 다시 불러와 주세요.", field="actual_date")
    at = datetime.combine(actual_date, time.fromisoformat(value), KST)
    if at > care_now():
        raise ApiError(422, "VALIDATION_FAILED", "아직 오지 않은 시각에 투약했다고 남길 수 없어요. 날짜와 시각을 확인해 주세요.", field="actual_time")
    return at.isoformat()


def result_line(req_type, text, *, actual_time=None, actual_at=None):
    """완료 때 남기는 처리 결과 한 줄. 비우면 시각 없는 기본 문장을 만들어요.

    완료 시각은 선생님이 버튼을 누른 때라 실제 인계·투약 시각이 아니에요. 보호자가 실제 시각으로 읽지 않게 넣지 않아요(지혜님 결정 12/02).
    """
    cleaned = (text or "").strip()
    if req_type == "medication" and actual_time:
        date = datetime.fromisoformat(actual_at).date() if actual_at else None
        prefix = f"{date.month}월 {date.day}일 " if date and date != care_now().date() else ""
        if not cleaned:
            return f"{prefix}{actual_time}에 투약했어요"
        line = cleaned if actual_time in cleaned else f"{actual_time} 투약 · {cleaned}"
        return prefix + line if prefix and prefix.strip() not in line else line
    return cleaned or RESULT_DONE[req_type]


def care_line(req_type, day, status, *, name=None, cancelled=False, result=None, when=None):
    """문의 답에 코드가 쓰는 상태 한 줄. 확인과 완료를 섞지 않고, 완료를 누른 시각은 쓰지 않아요."""
    label, done = ("투약", "투약 완료") if req_type == "medication" else ("귀가", "인계 완료")
    subject = f"{when or f'{day.month}월 {day.day}일'}에 접수된 {label} 요청{f'({name})' if name else ''}은"
    if status is None:
        return f"{subject} 없어요."
    if status == "completed":
        tail = f" 선생님이 남긴 결과: {result}" if result and result != RESULT_DONE[req_type] else ""
        return f"{subject} {done}로 표시돼 있어요.{tail}"
    if status == "rejected":
        return f"{subject} {'취소하신 상태예요' if cancelled else '원에서 처리할 수 없다고 답한 상태예요'}."
    if status == "assigned":
        return f"{subject} 선생님이 확인했어요. 아직 {done} 표시 전이에요."
    return f"{subject} 아직 선생님 확인 전이에요."


def note_result(line):
    """알림장 입력의 처리 결과. 선생님이 쓴 글이라 모델에 가기 전에 민감정보를 가려요."""
    return mask_sensitive(line) if line else None


def missed_request_check(request_type, request_id, sentence=None):
    if request_type in CARE_REQUEST_TYPES:
        return {"id": str(uuid4()), "item_key": request_type, "kind": "sensitive",
                "problem": "초안 뒤에 온 보호자 요청을 줄로 넣었어요.", "action": "넣은 줄이 요청과 맞는지 확인해 주세요.",
                "sentence": sentence, "request_id": str(request_id)}
    return {"id": str(uuid4()), "item_key": request_type, "kind": "request_missed",
            "problem": "보호자 요청을 초안에 반영해 주세요", "sentence": None, "request_id": str(request_id)}


def sync_request_note(content, checks, request, *, remove=False, existing_only=False, change="received"):
    """요청 ID로 줄·확인을 함께 교체한다. AI 원본은 호출 쪽에서도 바꾸지 않는다."""
    rid = str(request["request_id"])
    if request["type"] not in CARE_REQUEST_TYPES:
        return content, [c for c in checks if str(c.get("request_id")) != rid] + [
            missed_request_check(request["type"], rid)]
    def belongs(line):
        source = line.get("source") or {}
        return source.get("type") == "request" and rid in source_request_ids(source)

    if existing_only and not any(belongs(line) for line in content["items"]):
        return content, checks
    lines = [] if remove else care_lines([request])
    existing_only = existing_only or change == "undone"
    if change == "assigned":
        before_confirm = {**request, "care": {**(request.get("care") or {}), "confirmed_at": None}}
        previous = [line["value"] for line in care_lines([before_confirm])]
        current = [line["value"] for line in content["items"] if belongs(line)]
        if [line["value"] for line in lines] == previous or current != previous:
            return content, checks
    if change == "completed" and [line["value"] for line in lines] == [
            line["value"] for line in content["items"] if belongs(line)]:
        return content, checks
    result = deepcopy(content)
    kept = []
    for line in result["items"]:
        if belongs(line):
            remaining = [other for other in source_request_ids(line["source"]) if other != rid]
            if not remaining:
                continue
            line["source"].update(request_id=remaining[0], request_ids=remaining)
        kept.append(line)
    result["items"] = kept
    checks = [c for c in checks if str(c.get("request_id")) != rid]
    if lines:
        result["items"] = care_lines([request], existing=result["items"])
        checks.append(missed_request_check(request["type"], rid, lines[0]["value"]))
        if change == "care_message":
            checks[-1].update(problem="보호자가 요청에 글을 더 남겼어요.",
                              action="새 글을 읽고 이 줄이 맞는지 확인해 주세요.")
        elif change == "assigned":
            checks[-1].update(problem="선생님 확인이 줄에 반영됐어요.", action="줄을 확인해 주세요.")
        elif change == "completed":
            checks[-1].update(problem="투약·귀가 완료가 줄에 반영됐어요.", action="줄을 확인해 주세요.")
        elif change == "undone":
            checks[-1].update(problem="선생님이 투약·귀가 완료를 되돌렸어요.", action="줄이 지금 상태와 맞는지 확인해 주세요.")
    return result, checks


def unregistered_pickup_key(request_id, snapshot):
    identity = json.dumps([snapshot.get("pickup_name"), snapshot.get("pickup_relation")],
                          ensure_ascii=False, separators=(",", ":"))
    return f"unregistered_pickup:{request_id}:{identity}"


def input_detail(req_type, *, pickup_guardian_id=None, pickup_method=None, pickup_name=None, pickup_relation=None, pickup_time=None,
                 medication_name=None, medication_dose=None, medication_time=None):
    if req_type == "pickup":
        return {"pickup_guardian_id": str(pickup_guardian_id) if pickup_guardian_id else None,
                "pickup_name": pickup_name, "pickup_relation": pickup_relation, "pickup_time": pickup_time,
                **({"pickup_method": pickup_method} if pickup_method is not None else {})}
    if req_type == "medication":
        return dict(zip(MEDICATION_FIELDS, (medication_name, medication_dose, medication_time), strict=True))
    return {}


def _is_unregistered(req_type, state):
    return req_type == "pickup" and state.get("pickup_method") != "bus" and not state.get("pickup_guardian_id")


# 교직원 케어 목록 한 줄에 같이 내려 주는 칸(선생님 화면이 이름·양·고친 표시를 그려요)
LIST_KEYS = ("version", "unregistered_pickup", "missing_fields", "result_line", "medication_time", "pickup_time",
             "completed_at", "actual_time", "actual_at", "care_date", "date_unclear", "care_checks", "pickup_method", "bus_assigned",
             "bus_route_name", "bus_stop_name", "bus_unconfirmed", "pickup_name", "pickup_relation", "medication_name",
             "medication_dose", "changed_fields", "last_word", "field_edits", "pickup_checks", "pickup_notice", "pickup_recheck")


def care_view(events, req_type, care_detail, *, outbound_bus=None):
    fields = input_detail(req_type, **{k: care_detail.get(k) for k in (
        "pickup_guardian_id", "pickup_method", "pickup_name", "pickup_relation", "pickup_time", *MEDICATION_FIELDS)})
    result = {"pickup_time": None, "pickup_method": None, **fields, "version": 1,
              "unregistered_pickup": _is_unregistered(req_type, fields),
              "bus_assigned": None, "bus_route_name": None, "bus_stop_name": None, "bus_unconfirmed": False,
              "cancelled_by_parent": False, "rejection": None,
              "confirmed_at": None, "completed_at": None, "actual_time": None, "actual_at": None, "result_line": None,
              "care_checks": list(care_detail.get("care_checks") or ()), "changed_fields": [], "undone": None,
              "last_word": None, "field_edits": [], "pickup_checks": [], "pickup_recheck": False,
              "missing_fields": [key for key in MEDICATION_FIELDS if not (fields.get(key) or "").strip()]
              if req_type == "medication" else []}
    for event in events:
        detail = event["detail"]
        if detail.get("care_message") or event["action"] == "care_updated":
            result["version"] += 1
            result["confirmed_at"] = None
            result.update({"pickup_method": None, **fields})  # 확인이 풀리면 확인할 때 찍어 둔 인계자도 놓고 지금 저장된 사람을 보여요
            result["unregistered_pickup"] = _is_unregistered(req_type, result)
            result["pickup_checks"] = []
            if event["action"] == "care_updated":
                edited = sorted(detail.get("fields") or ())
                result["changed_fields"] = sorted({*result["changed_fields"], *edited})
                result["field_edits"].append({"at": event["created_at"], "fields": edited})
                if last := result["last_word"]:  # 칸이 바뀌었으니 글이 아직 살아 있는지 다시 읽어야 해요
                    last.update(differs=None, edited_after=sorted({*last["edited_after"], *edited}))
            else:
                result["last_word"] = {"message_id": detail.get("message_id"), "sent_at": event["created_at"],
                                       "differs": None, "edited_after": []}
        elif "last_word_differs" in detail:  # 그 판을 읽은 답만 써요. 읽는 사이 글이나 칸이 또 바뀌었으면 버려요
            if result["last_word"] and detail.get("version") == result["version"]:
                result["last_word"]["differs"] = detail["last_word_differs"]
        elif detail.get("care_decision") == "confirm":
            result.update(detail.get("pickup_snapshot", {}))
            result["unregistered_pickup"] = _is_unregistered(req_type, result)
            result["confirmed_at"] = event["created_at"]
            if result["unregistered_pickup"] or detail.get("pickup_check"):
                result["pickup_checks"] = [
                    {"step": "confirm", "method": detail.get("pickup_check"),
                     "at": event["created_at"], "by": event.get("actor_name")},
                ]
        elif detail.get("care_decision") == "complete":
            result["completed_at"] = event["created_at"]
            result["actual_time"] = detail.get("actual_time")
            result["actual_at"] = detail.get("actual_at")
            result["result_line"] = detail.get("result_line")
            result["undone"] = None
            if result["unregistered_pickup"] or detail.get("pickup_check"):
                result["pickup_checks"] = [
                    *(c for c in result["pickup_checks"] if c["step"] != "complete"),
                    {"step": "complete", "method": detail.get("pickup_check"),
                     "at": event["created_at"], "by": event.get("actor_name")},
                ]
        elif detail.get("care_decision") == "undo":
            # 잘못 누른 완료를 되돌려요. 확인한 상태는 그대로고, 결과 한 줄과 인계 확인 기록도 같이 지워요.
            result.update(completed_at=None, actual_time=None, actual_at=None, result_line=None,
                          undone={"reason_text": detail.get("reason_text"), "at": event["created_at"],
                                  "actual_time": detail.get("undone_actual_time"), "actual_at": detail.get("undone_actual_at")})
            result["pickup_checks"] = [c for c in result["pickup_checks"] if c["step"] != "complete"]
        elif detail.get("care_decision") == "reject":
            result["rejection"] = {"reason_code": "other", "reason_text": detail["reason_text"]}
        elif detail.get("cancelled_by_parent"):
            result["cancelled_by_parent"] = True
    if req_type == "pickup" and result.get("pickup_method") == "bus":
        result["bus_unconfirmed"] = "pickup_method" in care_detail.get("ai_read_fields", ()) or any(result.get(k) for k in ("pickup_guardian_id", "pickup_name", "pickup_relation"))
        result["bus_assigned"] = outbound_bus is not None
        result["bus_route_name"] = outbound_bus["route_name"] if outbound_bus else None
        result["bus_stop_name"] = outbound_bus["stop_name"] if outbound_bus else None
    return result


def check_decision(req_type, status, care, body):
    if req_type not in CARE_REQUEST_TYPES:
        raise ApiError(409, "INVALID_TRANSITION")
    # 요청 행을 잠근 뒤 검사해요. 새 보호자 글 뒤의 옛 확인·완료는 모두 거부해요.
    if body.version != care["version"]:
        raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=care["version"])
    if body.decision == "reject":
        if status not in OPEN_CARE_STATUSES:
            raise ApiError(409, "INVALID_TRANSITION")
        return "rejected"
    if body.decision == "undo":
        if status != "completed" or care["completed_at"] is None:
            raise ApiError(409, "INVALID_TRANSITION")
        return "assigned"
    if "date" in care.get("care_checks", ()) and care.get("care_date") is None:
        raise ApiError(422, "VALIDATION_FAILED", field="care_date")
    expected_guardian = care.get("pickup_guardian_id")
    if (str(body.pickup_guardian_id) if body.pickup_guardian_id else None) != expected_guardian:
        raise ApiError(422, "VALIDATION_FAILED", field="pickup_guardian_id")
    if getattr(body, "pickup_check", None) is not None and (req_type != "pickup" or not (care["unregistered_pickup"] or care.get("pickup_recheck"))):
        raise ApiError(422, "VALIDATION_FAILED", field="pickup_check")
    if getattr(body, "actual_time", None) is not None and req_type != "medication":
        raise ApiError(422, "VALIDATION_FAILED", field="actual_time")
    target = "assigned" if body.decision == "confirm" else "completed"
    # 같은 입력 판의 같은 단계 재전송은 이력·알림을 늘리지 않아요.
    if status == target and care["confirmed_at"] is not None:
        return None
    expected = "received" if body.decision == "confirm" else "assigned"
    if status != expected or (body.decision == "complete" and care["confirmed_at"] is None):
        raise ApiError(409, "INVALID_TRANSITION")
    if care.get("unregistered_pickup") or care.get("pickup_recheck"):
        allowed = {"confirm": {"guardian_call", "guardian_direct", "id_checked"},
                   "complete": {"guardian_call", "id_checked", "both"}}
        if getattr(body, "pickup_check", None) not in allowed[body.decision]:
            raise ApiError(422, "VALIDATION_FAILED", "직접 확인한 방법을 고른 뒤 아이를 인계해 주세요.", field="pickup_check")
    bus_check = getattr(body, "bus_check", False)
    if bus_check and (req_type != "pickup" or care.get("pickup_method") != "bus"):
        raise ApiError(422, "VALIDATION_FAILED", field="bus_check")
    if care.get("pickup_method") == "bus" and (care.get("bus_assigned") is False or care.get("bus_unconfirmed")) and not bus_check:
        raise ApiError(422, "VALIDATION_FAILED", "보호자에게 하원 방법과 탑승·정류장을 확인한 뒤 체크해 주세요.", field="bus_check")
    if req_type == "medication" and body.decision == "complete":
        medication_actual_at(care, getattr(body, "actual_time", None), getattr(body, "actual_date", None))
    if req_type == "medication" and (problem := medication_problem(care)):
        raise ApiError(422, "VALIDATION_FAILED", problem[1], field=problem[0])
    return target


def check_parent_change(req_type, status, care, version=None):
    if req_type not in CARE_REQUEST_TYPES or status not in OPEN_CARE_STATUSES:
        raise ApiError(409, "INVALID_TRANSITION")
    if version is not None and version != care["version"]:
        raise ApiError(409, "CARD_VERSION_CONFLICT", "요청 내용이 바뀌었어요. 최신 내용을 확인하고 다시 고쳐 주세요.",
                       current_version=care["version"])


def updated_detail(req_type, previous, body):
    """(새 care_detail, 고친 칸 이름). 할 날(care_date)은 요청의 열이라 부른 쪽이 저장하고, 여기는 사람이 고른 날이라고만 적어요."""
    changes = body.model_dump(exclude_unset=True, exclude={"version"}, mode="json")
    fields = list(changes)
    allowed = set(input_detail(req_type)) | ({"pickup_method"} if req_type == "pickup" else set())
    if changes.pop("care_date", None):
        checks = [c for c in previous.get("care_checks") or () if c != "date"]
        previous = {**previous, "care_date_source": "screen", **({"care_checks": checks} if "care_checks" in previous else {})}
        previous = {key: value for key, value in previous.items()
                    if key not in ("split_date_unclear", "date_read_pending", "date_context", "date_named_before")}
    invalid = changes.keys() - allowed
    if invalid:
        raise ApiError(422, "VALIDATION_FAILED", field=sorted(invalid)[0])
    if req_type == "pickup":
        if "pickup_method" in changes or any(changes.get(k) not in (None, "") for k in ("pickup_guardian_id", "pickup_name", "pickup_relation")):
            previous = dict(previous)
            for key in ("ai_read_fields", "care_checks"):
                if key in previous:
                    previous[key] = [k for k in previous[key] or () if k != "pickup_method"]
        if changes.get("pickup_method") == "bus":
            previous = {**previous, "pickup_guardian_id": None, "pickup_name": None, "pickup_relation": None}
        elif previous.get("pickup_method") == "bus" and "pickup_method" not in changes and any(
                changes.get(key) not in (None, "") for key in ("pickup_guardian_id", "pickup_name", "pickup_relation")):
            previous = {**previous, "pickup_method": "person"}
    # 등록 인계자를 바꾸면 이전 사람의 이름·관계를 새 사람에게 붙이지 않아요.
    if "pickup_guardian_id" in changes and changes["pickup_guardian_id"] != previous.get("pickup_guardian_id"):
        previous = {**previous, "pickup_name": None, "pickup_relation": None}
    return {**previous, **changes}, fields


def with_said_over(req_type, detail, previous, last_word):
    """이어 쓴 글 뒤에 칸을 고치면, 그 글을 쓸 때의 칸 값을 남겨요. 글과 고친 칸 가운데 무엇이 지금 뜻인지 AI가 견줘 읽어요."""
    if not last_word or (previous.get("said_over") or {}).get("message_id") == last_word["message_id"]:
        return detail
    return {**detail, "said_over": {"message_id": last_word["message_id"],
                                    "fields": {key: previous.get(key) for key in (*input_detail(req_type), *(("pickup_method",) if req_type == "pickup" else ()))}}}


RELATIONS = {"mother": "엄마", "father": "아빠", "grandparent": "조부모", "other": None}  # 등록된 보호자의 관계 값. 직접 적은 관계는 그대로 써요


def together(first, rows, *, detail=lambda r: r["care_detail"], day=lambda r: r["care_date"]):
    """함께 접수한 요청 가운데 보호자에게 이어 보일 것 (요청, 까닭): 같은 약의 다른 날은 "day", 같은 날의 다른 약은 "med".
    날도 약도 다른 것은 그날이나 그 약의 요청에서 이어 볼 수 있어 뺀다."""
    med = detail(first).get("med_index")
    return [(row, "day" if detail(row).get("med_index") == med else "med") for row in rows
            if row is not first and (detail(row).get("med_index") == med or day(row) == day(first))]


def edited_title(req_type, detail, title):
    """보호자가 칸을 고친 뒤의 제목. 알림과 요청 목록에 고치기 전 약의 양이나 시각이 남지 않게 해요. 보호자 글(body)은 그대로예요."""
    if req_type == "pickup" and detail.get("pickup_method") == "bus":
        return " · ".join(filter(None, ["통학버스", (detail.get("pickup_time") or "").strip()])) or title
    keys = MEDICATION_FIELDS if req_type == "medication" else ("pickup_name", "pickup_relation", "pickup_time")
    values = [(detail.get(key) or "").strip() for key in keys]
    if req_type == "pickup":
        values[1] = RELATIONS.get(values[1], values[1])
    return " · ".join(filter(None, values)) or title


def note_content(content, requests):
    result = deepcopy(content)
    for line in result["items"]:
        line.pop("request_status", None)
        line.pop("request_statuses", None)
        source = line.get("source", {})
        req = requests.get(str(source.get("request_id")))
        if (line["key"] in CARE_REQUEST_TYPES and source.get("type") == "request"
                and req and req["type"] == line["key"]):
            line["request_status"] = req["status"]
            if source.get("request_ids"):
                line["request_statuses"] = {rid: requests[rid]["status"] for rid in source_request_ids(source)
                                            if rid in requests and requests[rid]["type"] == line["key"]}
    return result
