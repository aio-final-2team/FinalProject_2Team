"""[TEST] 원문을 내보내지 않고 실제로 결정한 값만 보고한다."""

from unittest.mock import Mock

from app.modules.consultations.slot_audit import Candidates
from app.modules.cards import audit as review_audit
from app.modules.orchestration import flow_audit
from app.modules.orchestration.interfaces import RoleResult, WorkItem


def test_tool_mode_and_bad_input():
    private = "[TEST] 다른 아이에 대한 질문"
    calls = []
    flow_audit.step(calls, {"documents": ()}, [private], "TypeError")
    flow_audit.step(calls, {"documents": ()}, "documents", None)
    result = RoleResult(WorkItem(1, "inquiry"))
    logged = flow_audit.measured(result, Mock(), calls, False)
    assert logged == result and logged.audit["failed_step"] == 1
    assert logged.audit["steps_used"] == 2 and private not in str(logged.audit)
    assert calls[0]["tool"] == "invalid" and review_audit.release(private) == "manual"


def test_source_survives_server_limit_and_stays_out_of_candidate():
    private = "[TEST] 개인 희망 시각"
    rows = Candidates([{"id": 1}], {"after": private}, None)
    assert rows[:3].source == "current" and private not in str(rows)
    assert rows[0] == {"id": 1}


def test_classification_never_guesses_original():
    private = "[TEST] 위험 판단 내용"
    result = flow_audit.classification({"risk_level": "urgent", "urgency": "urgent"}, {"risk_level": private})
    assert result["code"] == "H6" and private not in str(result)
    assert result["proposed_risk_level"] is None and result["code_raised"] is None
    assert flow_audit.classification({"risk_level": "urgent", "urgency": "normal"}, {})["code"] == "H6"
