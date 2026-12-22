"""[TEST] 원접수 종료와 명부 변경이 부가 업무 검토에 미치는 경계를 검증한다."""

from types import SimpleNamespace

import pytest

from app.modules.orchestration import review_actions


@pytest.mark.parametrize("work_type", [None, "pickup", "inquiry", "consultation"])
@pytest.mark.parametrize("status", ["sent_or_booked", "completed", "rejected"])
def test_primary_care_closes_without_closing_secondary_work(work_type, status):
    row = dict(source_kind="request", classroom_id="room", child_id="child", work_type=work_type,
               version=1, stale=False)
    req = dict(type="pickup", body="[TEST] 요청", status=status, classroom_id="room", child_id="child")
    result = review_actions._prepare(row, [], req)
    assert result["stale"] is (work_type in (None, "pickup"))
    assert result["version"] == 1 and not result["confirmed"]


@pytest.mark.parametrize("changed", ["classroom_id", "child_id"])
@pytest.mark.parametrize("work_type", [None, "pickup", "inquiry", "consultation"])
def test_roster_change_invalidates_every_review(changed, work_type):
    row = dict(source_kind="request", classroom_id="room", child_id="child", work_type=work_type,
               version=1, stale=False)
    req = dict(type="pickup", body="[TEST] 요청", status="received", classroom_id="room", child_id="child")
    req[changed] = "changed"
    assert review_actions._prepare(row, [], req)["stale"]


def test_new_input_stays_stale_and_missing_source_stays_stale():
    row = dict(source_kind="request", classroom_id="room", child_id="child", work_type="consultation",
               version=1, stale=True)
    req = dict(type="complaint", body="[TEST] 요청", status="completed", classroom_id="room", child_id="child")
    assert review_actions._prepare(row.copy(), [], req)["stale"]
    row["stale"] = False
    assert review_actions._prepare(row, [], None)["stale"]


@pytest.mark.parametrize("work_type", ["inquiry", "consultation"])
def test_staff_work_without_parent_request_has_no_followup_action(work_type):
    teacher = SimpleNamespace(id="teacher", role="teacher")
    row = dict(dispatch_status="done", status="pending", assignee_id=teacher.id, confirmed=False,
               holds={}, card_id=None, followup_request_id=None, kind="reply_draft",
               request_type=None, work_type=work_type, source_kind="staff_instruction")
    # 교직원 지시는 원문을 저장하지 않아 재점검도 막힌다(w7) — 후속 접수 버튼도 없어야 한다
    assert review_actions.actions(teacher, row) == ["confirm"]
