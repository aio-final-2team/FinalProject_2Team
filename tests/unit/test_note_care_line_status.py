"""[TEST] 담임 확인 상태에 따른 하원·투약 알림장 문장 및 동기화·감사 대조 단위 시험."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from agents.graphs.daily_note import care_lines, draft_daily_notes
from agents.llm import ModelError
from app.core.care import sync_request_note
from app.modules.daily_notes import audit, stub_writer


class _FailModel:
    def scoped(self, about):
        return self

    def json(self, system, user):
        raise ModelError("stub fail")


def _payload(requests):
    return {
        "input_id": "i1",
        "note_date": "2026-12-30",
        "classroom": {"name": "별님반"},
        "activities": "[TEST] 블록 놀이",
        "supplies": "",
        "menu": None,
        "children": [
            {"child_id": "c1", "display_name": "하늘", "memo": "", "requests": requests}
        ],
    }


def _pickup_care(*, guardian=None, name=None, relation=None, time=None,
                 confirmed=False, completed=False, result_line=None,
                 cancelled=False, rejected=False):
    return {
        "pickup_guardian_id": guardian,
        "pickup_name": name,
        "pickup_relation": relation,
        "pickup_time": time,
        "confirmed_at": "2026-12-30T10:00:00+09:00" if (confirmed or completed) else None,
        "completed_at": "2026-12-30T16:05:00+09:00" if completed else None,
        "result_line": result_line,
        "cancelled_by_parent": cancelled,
        "rejection": {"reason_text": "[TEST] 반려"} if rejected else None,
    }


def _med_care(*, complete=True, confirmed=False, completed=False, result_line=None,
              cancelled=False, rejected=False):
    return {
        "medication_name": "[TEST] 해열 시럽" if complete else None,
        "medication_dose": "5ml" if complete else None,
        "medication_time": "점심 뒤" if complete else None,
        "missing_fields": [] if complete else ["medication_name", "medication_dose", "medication_time"],
        "confirmed_at": "2026-12-30T10:00:00+09:00" if (confirmed or completed) else None,
        "completed_at": "2026-12-30T13:05:00+09:00" if completed else None,
        "result_line": result_line,
        "cancelled_by_parent": cancelled,
        "rejection": {"reason_text": "[TEST] 반려"} if rejected else None,
    }


@pytest.mark.parametrize("state,confirmed,completed,result_line", [
    ("received", False, False, None),
    ("assigned", True, False, None),
    ("completed", True, True, "[TEST] 할머니께 인계했어요"),
    ("undone", True, False, None),
])
@pytest.mark.parametrize("time,time_label", [("16:00", "오후 4시"), (None, None)])
def test_pickup_relation_only_uses_relation_without_checking_phrase(state, confirmed, completed, result_line, time, time_label):
    req = {
        "request_id": "r1",
        "type": "pickup",
        "text": "[TEST] 오늘 4시에 할머니가 데리러 가요",
        "care": _pickup_care(relation="할머니", time=time, confirmed=confirmed, completed=completed, result_line=result_line),
    }
    [line] = care_lines([req])
    expected = f"할머니 {time_label} 인계 요청이 있었어요" if time_label else "할머니 인계 요청이 있었어요"
    if completed:
        expected += f" — {result_line}"
    assert line["value"] == expected
    assert "확인하고 있어요" not in line["value"]


@pytest.mark.parametrize("state,confirmed,completed,result_line", [
    ("received", False, False, None),
    ("assigned", True, False, None),
    ("completed", True, True, "[TEST] 16시에 인계했어요"),
    ("undone", True, False, None),
])
@pytest.mark.parametrize("time,time_label", [("16:00", "오후 4시"), (None, None)])
def test_pickup_name_and_relation_and_registered_guardian(state, confirmed, completed, result_line, time, time_label):
    for guardian, rel, prefix in ((None, "할머니", "김영희(할머니)"), ("g1", "엄마", "김영희")):
        req = {
            "request_id": "r1",
            "type": "pickup",
            "text": "[TEST] 귀가 요청",
            "care": _pickup_care(guardian=guardian, name="김영희", relation=rel, time=time,
                                 confirmed=confirmed, completed=completed, result_line=result_line),
        }
        [line] = care_lines([req])
        expected = f"{prefix} {time_label} 인계 요청이 있었어요" if time_label else f"{prefix} 인계 요청이 있었어요"
        if completed:
            expected += f" — {result_line}"
        assert line["value"] == expected


@pytest.mark.parametrize("state,confirmed,completed,result_line,head", [
    ("received", False, False, None, "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
    ("assigned", True, False, None, "하원 요청을 선생님이 확인했어요."),
    ("completed", True, True, "[TEST] 보호자께 인계했어요", "하원 요청을 선생님이 확인했어요."),
    ("completed_no_result", True, True, None, "하원 요청을 선생님이 확인했어요."),
    ("undone", True, False, None, "하원 요청을 선생님이 확인했어요."),
])
@pytest.mark.parametrize("time,time_label", [("16:00", "오후 4시"), (None, None)])
def test_pickup_without_name_or_relation_tracks_confirmation_state(state, confirmed, completed, result_line, head, time, time_label):
    req = {
        "request_id": "r1",
        "type": "pickup",
        "text": "[TEST] 오늘 데리러 가요",
        "care": _pickup_care(time=time, confirmed=confirmed, completed=completed, result_line=result_line),
    }
    [line] = care_lines([req])
    expected = f"{head} 희망 시각은 {time_label}예요." if time_label else head
    if completed and result_line:
        expected += f" — {result_line}"
    assert line["value"] == expected


def test_pickup_whitespace_only_name_and_relation_treated_as_empty():
    req = {
        "request_id": "r1",
        "type": "pickup",
        "text": "[TEST] 데리러 가요",
        "care": _pickup_care(name="   ", relation="  ", time="16:00", confirmed=True),
    }
    [line] = care_lines([req])
    assert line["value"] == "하원 요청을 선생님이 확인했어요. 희망 시각은 오후 4시예요."


def test_pickup_cancelled_or_rejected_are_excluded():
    assert care_lines([
        {"request_id": "r1", "type": "pickup", "text": "[TEST] 취소", "care": _pickup_care(relation="할머니", cancelled=True)},
        {"request_id": "r2", "type": "pickup", "text": "[TEST] 거절", "care": _pickup_care(relation="할머니", rejected=True)},
    ]) == []


@pytest.mark.parametrize("state,confirmed,completed,result_line,expected", [
    ("received", False, False, None, "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
    ("assigned", True, False, None, "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"),
    ("completed", True, True, "[TEST] 13시에 먹였어요", "투약 요청을 선생님이 확인했어요. — [TEST] 13시에 먹였어요"),
    ("completed_no_result", True, True, None, "투약 요청을 선생님이 확인했어요."),
    ("undone", True, False, None, "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"),
])
def test_medication_missing_fields_tracks_confirmation_and_never_implies_given(state, confirmed, completed, result_line, expected):
    req = {
        "request_id": "r1",
        "type": "medication",
        "text": "[TEST] 약 먹여 주세요",
        "care": _med_care(complete=False, confirmed=confirmed, completed=completed, result_line=result_line),
    }
    [line] = care_lines([req])
    assert line["value"] == expected
    if not completed:
        assert "아직 투약 완료 표시 전이에요" in line["value"] or "확인하고 있어요" in line["value"]


@pytest.mark.parametrize("state,confirmed,completed,result_line,expected", [
    ("received", False, False, None, "[TEST] 해열 시럽 5ml, 점심 뒤 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)"),
    ("assigned", True, False, None, "[TEST] 해열 시럽 5ml, 점심 뒤 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)"),
    ("completed", True, True, "[TEST] 13시에 먹였어요", "[TEST] 해열 시럽 5ml, 점심 뒤 — [TEST] 13시에 먹였어요"),
])
def test_medication_complete_fields_keep_existing_text(state, confirmed, completed, result_line, expected):
    req = {
        "request_id": "r1",
        "type": "medication",
        "text": "[TEST] 약 먹여 주세요",
        "care": _med_care(complete=True, confirmed=confirmed, completed=completed, result_line=result_line),
    }
    [line] = care_lines([req])
    assert line["value"] == expected


def test_medication_cancelled_or_rejected_are_excluded():
    assert care_lines([
        {"request_id": "r1", "type": "medication", "text": "[TEST] 취소", "care": _med_care(complete=False, cancelled=True)},
        {"request_id": "r2", "type": "medication", "text": "[TEST] 거절", "care": _med_care(complete=False, rejected=True)},
    ]) == []


def test_graph_stub_and_error_recovery_match_care_lines():
    requests = [
        {"request_id": "p1", "type": "pickup", "text": "[TEST] 할머니", "care": _pickup_care(relation="할머니", time="16:00", confirmed=True)},
        {"request_id": "p2", "type": "pickup", "text": "[TEST] 하원", "care": _pickup_care(time="16:00", confirmed=True)},
        {"request_id": "m1", "type": "medication", "text": "[TEST] 약", "care": _med_care(complete=False, confirmed=True)},
    ]
    expected = care_lines(requests)
    data = _payload(requests)
    [stub_note] = stub_writer.write(data)
    [graph_note] = draft_daily_notes(data, _FailModel(), _FailModel(), workers=1)
    assert [i for i in stub_note["content"]["items"] if i["source"]["type"] == "request"] == expected
    assert [i for i in graph_note["content"]["items"] if i["source"]["type"] == "request"] == expected


def test_sync_request_note_on_assigned():
    # 이름·관계 없는 하원: 확인 시 줄 교체 + 확인 항목 추가
    before_req = {"request_id": "p1", "type": "pickup", "text": "[TEST] 하원", "care": _pickup_care(time="16:00", confirmed=False)}
    after_req = {"request_id": "p1", "type": "pickup", "text": "[TEST] 하원", "care": _pickup_care(time="16:00", confirmed=True)}
    content = {"items": care_lines([before_req])}
    synced, checks = sync_request_note(content, [], after_req, existing_only=True, change="assigned")
    assert synced["items"][0]["value"] == "하원 요청을 선생님이 확인했어요. 희망 시각은 오후 4시예요."
    assert len(checks) == 1
    assert checks[0]["problem"] == "선생님 확인이 줄에 반영됐어요."
    assert checks[0]["action"] == "줄을 확인해 주세요."
    assert checks[0]["sentence"] == synced["items"][0]["value"]

    # 칸 빈 투약: 확인 시 줄 교체 + 확인 항목 추가
    med_before = {"request_id": "m1", "type": "medication", "text": "[TEST] 약", "care": _med_care(complete=False, confirmed=False)}
    med_after = {"request_id": "m1", "type": "medication", "text": "[TEST] 약", "care": _med_care(complete=False, confirmed=True)}
    med_synced, med_checks = sync_request_note({"items": care_lines([med_before])}, [], med_after, existing_only=True, change="assigned")
    assert med_synced["items"][0]["value"] == "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"
    assert med_checks[0]["problem"] == "선생님 확인이 줄에 반영됐어요."

    # 문장이 그대로인 요청(관계만 있는 하원): content/checks 변경 없음
    same_req = {"request_id": "p2", "type": "pickup", "text": "[TEST] 할머니", "care": _pickup_care(relation="할머니", time="16:00", confirmed=False)}
    same_after = {"request_id": "p2", "type": "pickup", "text": "[TEST] 할머니", "care": _pickup_care(relation="할머니", time="16:00", confirmed=True)}
    orig_content = {"items": care_lines([same_req])}
    orig_checks = [{"id": "keep-1", "request_id": "other"}]
    out_content, out_checks = sync_request_note(orig_content, orig_checks, same_after, existing_only=True, change="assigned")
    assert (out_content, out_checks) == (orig_content, orig_checks)

    # 원래 알림장에 없던 요청: existing_only=True면 새로 끼워 넣지 않음
    empty_content = {"items": []}
    out_content2, out_checks2 = sync_request_note(empty_content, [], after_req, existing_only=True, change="assigned")
    assert (out_content2, out_checks2) == (empty_content, [])

    # 선생님이 직접 고친 줄은 confirm(change="assigned")에서 덮어쓰지 않고 그대로 유지
    edited_content = {"items": [{**care_lines([before_req])[0], "value": "[TEST] 선생님이 직접 고친 하원 문장"}]}
    edited_checks = [{"id": "keep-2", "request_id": "other"}]
    out_edited, out_edited_checks = sync_request_note(edited_content, edited_checks, after_req, existing_only=True, change="assigned")
    assert (out_edited, out_edited_checks) == (edited_content, edited_checks)


def test_audit_completion_and_care_counts_accept_updated_lines():
    cases = [
        ("pickup", _pickup_care(relation="할머니", time="16:00", confirmed=True), "[TEST] 오후 4시에 할머니께 인계했어요"),
        ("pickup", _pickup_care(time="16:00", confirmed=True), "[TEST] 오후 4시에 인계했어요"),
        ("pickup", _pickup_care(time=None, confirmed=True), "[TEST] 보호자께 인계했어요"),
        ("medication", _med_care(complete=False, confirmed=True), "[TEST] 13시에 투약했어요"),
    ]
    for kind, care, result_line in cases:
        req = {"id": uuid4(), "type": kind, "body": "[TEST] 원문", "care_detail": care}
        body = SimpleNamespace(decision="complete", result_line=result_line, actual_time=None)
        done = audit.completion(req, care, body)
        assert done["unexpected_time_count"] == 0

        completed_care = {**care, "completed_at": "2026-12-30T16:05:00+09:00", "result_line": result_line}
        rid = str(req["id"])
        lines = care_lines([{"request_id": rid, "type": kind, "text": req["body"], "care": completed_care}])
        note = {"child_id": "c1", "content": {"items": lines}}
        snapshot = {"c1": {rid: (kind, [line["value"] for line in lines])}}
        counts = audit.care_counts(note, snapshot)
        assert counts == {"care_checked": 1, "medication_mismatch": 0, "pickup_mismatch": 0}
