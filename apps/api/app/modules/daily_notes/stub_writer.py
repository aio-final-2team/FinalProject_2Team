"""T32 영민 그래프로 교체, T29에 Celery 워커로 이동.

입구는 write(payload) -> 아이별 {child_id, content, open_checks} 목록이다.
대역은 입력 원문만 옮긴다. 저장·상태·이벤트 처리는 runner가 맡는다.
"""

from agents.graphs.daily_note import care_lines, code_checks, common_lines
from app.core.constants import CARE_REQUEST_TYPES


def common_content(payload):
    return {"items": list(common_lines(payload).values())}


def other_child_checks(payload, child, content):
    names = payload.get("roster_names", [c["display_name"] for c in payload["children"]])
    own = [line for line in content["items"] if line["key"] not in ("day", "supplies", "meal")]
    return [{"id": f"other-child-{i}", **check} for i, check in enumerate(code_checks(own, child, names))
            if check["kind"] == "other_child"]


def failed_child(payload, child):
    return {"child_id": child["child_id"], "content": common_content(payload), "open_checks": [
        {"id": "draft-failed", "item_key": "child", "kind": "draft_failed",
         "problem": "아이 메모 초안을 만들지 못했어요. 직접 확인해 주세요", "sentence": None}]}


def write_child(payload, child, index):
    content = common_content(payload)
    checks = [{"id": "c1", "item_key": "supplies", "kind": "date_check",
               "problem": "준비물 날짜를 확인해 주세요", "sentence": payload["supplies"]}] if index == 0 else []
    if child["memo"].strip():
        content["items"].append({"key": "child", "label": "아이 메모", "value": child["memo"],
                                 "source": {"type": "teacher_input"}})
        if any(word in child["memo"] for word in ("열", "다침", "약")):
            checks.append({"id": "sensitive", "item_key": "child", "kind": "sensitive",
                           "problem": "건강 관련 메모를 확인해 주세요", "sentence": child["memo"]})
    content["items"].extend(care_lines(child["requests"]))
    for request in child["requests"]:
        if request["type"] not in CARE_REQUEST_TYPES:
            content["items"].append({"key": request["type"], "label": "보호자 요청", "value": request["text"],
                                     "source": {"type": "request", "request_id": request["request_id"]}})
    checks.extend({"id": f"care-{i}", **check} for i, check in enumerate(code_checks(content["items"], child, [])))
    checks.extend(other_child_checks(payload, child, content))
    return {"child_id": child["child_id"], "content": content, "open_checks": checks}


def write(payload):
    if "[실패]" in payload["activities"]:
        raise RuntimeError("대역 writer 전체 실패")
    result = []
    for index, child in enumerate(payload["children"]):
        try:
            result.append(write_child(payload, child, index))
        except Exception:
            result.append(failed_child(payload, child))
    return result
