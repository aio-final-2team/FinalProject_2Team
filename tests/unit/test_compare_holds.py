"""두 설계가 같이 쓰는 사람 확인 조건이 구조화된 값만 보고 정해지는지 봐요."""

from agents.compare import holds


def test_date_conflict_holds_with_evidence_and_ignores_clean_check():
    stop = holds.date_conflict({"facts": [{"id": 30, "date": "2026-12-17"}, {"id": 31, "date": "2026-12-18"}],
                                "conflicts": [{"kind": "date"}]})
    assert (stop.code, stop.hold, stop.escalate, stop.evidence) == ("H1", True, False, (30, 31))
    assert holds.date_conflict({"facts": [{"id": 30}], "conflicts": []}) is None


def test_tool_failure_holds_only_real_faults():
    assert holds.tool_failure("consult_slots", RuntimeError("도구 장애 주입")).code == "H2"
    assert not holds.tool_failure("consult_slots", RuntimeError()).escalate
    for mistake in (ValueError(), PermissionError(), TypeError()):
        assert holds.tool_failure("documents", mistake) is None


def test_answer_gap_keeps_partial_answers_moving():
    assert holds.answer_gap({"no_evidence": True, "partial": False}).code == "H3"
    assert holds.answer_gap({"conflict": True}).code == "H3"
    assert holds.answer_gap({"no_evidence": True, "partial": True}) is None
    assert holds.answer_gap({"no_evidence": False}) is None


def test_photo_consent_escalates_missing_faces():
    stop = holds.photo_consent([{"id": "p1", "consent_missing": True}, {"id": "p2", "consent_missing": False}])
    assert (stop.code, stop.escalate, stop.evidence) == ("H4", True, ("p1",))
    assert holds.photo_consent([{"id": "p2", "consent_missing": False}]) is None


def test_empty_close_asks_for_inputs_only_when_all_empty():
    stop = holds.empty_close("", [], [])
    assert stop.code == "H5" and stop.needs_info
    assert holds.empty_close("블록 놀이", [], []) is None
    assert holds.empty_close("", [{"id": 1}], []) is None


def test_classification_gates_before_workers():
    urgent = holds.classification({"risk_level": "urgent", "urgency": "normal"})
    assert (urgent.hold, urgent.escalate, urgent.skip_worker) == (False, True, True)
    assert holds.classification({"risk_level": "uncertain"}).hold
    scope = holds.classification({"risk_level": "normal", "urgency": "normal", "out_of_scope_kind": "other_family"})
    assert (scope.code, scope.hold, scope.escalate, scope.skip_worker) == ("H7", True, True, True)
    assert holds.classification({"risk_level": "normal", "urgency": "normal", "out_of_scope_kind": None}) is None
    assert holds.slots_empty([]) and not holds.slots_empty([{"start": "x"}])
