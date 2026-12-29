"""[TEST] 시험판과 실제 A 경계의 호환성."""

from dataclasses import replace
from datetime import datetime
from importlib import import_module
from inspect import getmembers, isfunction, signature
from typing import get_args, get_type_hints
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.compare import holds
from agents.compare.design_a import Design
from agents.graphs.role_policy import FORBIDDEN_TOOLS, ROLE_TOOLS, WRITE_KINDS, check_tool
from agents.graphs.work_types import ROUTES, Role, WorkType
from app.core import scope
from app.core.config import load_settings
from app.core.schedule import KST
from app.core.users import User
from app.modules.orchestration import interfaces as api
from app.modules.orchestration.scope import build_scope


def test_routes_match_design_a():
    # 자료를 읽는 일은 감독이 고르지 않고 코드가 바로 맡겨서, 비교용 설계에는 없어요.
    assert ROUTES == Design.routes | {"menu_read": "schedule", "event_read": "schedule", "doc_compare": "schedule"}
    assert set(get_args(WorkType)) == ROUTES.keys() == WRITE_KINDS.keys()
    assert set(get_args(Role)) == set(ROUTES.values()) == ROLE_TOOLS.keys()


def test_role_tools_deny_other_owners_and_human_actions():
    # 실제 보호자 문의는 사진·식단을 더하고, 옛 행사 조회는 비교판에만 남겨요.
    assert {role: tuple(t for t in tools if t not in ("photo_activities", "meals")) for role, tools in ROLE_TOOLS.items()} == {
        name: tuple(t for t in role.tools if t not in {"event_check", "schedule_read"}) for name, role in Design.roles.items()}
    assert [role for role, tools in ROLE_TOOLS.items() if "photo_activities" in tools] == ["reply"]
    for job, role in ROUTES.items():
        for name in FORBIDDEN_TOOLS[role] | {"send", "publish", "book", "confirm"}:
            with pytest.raises(PermissionError):
                check_tool(role, job, name, {})
    with pytest.raises(PermissionError):
        check_tool("reply", "photo", "write_card", {"kind": "needs_info", "payload": {"text": "[TEST]"}})
    with pytest.raises(PermissionError):
        check_tool("reply", "inquiry", "write_card", {"kind": "needs_info", "payload": {"text": "[TEST]"}})
    with pytest.raises(PermissionError):
        check_tool("note", "pickup", "draft_daily_notes", {})
    for kind in ("menu", "schedule", "notice", "policy"):
        check_tool("reply", "complaint", "documents", {"doc_type": kind, "query": "[TEST]"})
    for tool in ("child_records", "daily_notes", "photo_activities", "care", "forecast", "schedule_read"):
        with pytest.raises(PermissionError):
            check_tool("reply", "complaint", tool, {})
    with pytest.raises(PermissionError):
        check_tool("reply", "complaint", "documents", {"doc_type": "consult_timetable", "query": "[TEST]"})


def test_card_kind_and_target_are_bound_to_work():
    slots = {"kind": "consult_slots", "payload": {}}
    check_tool("schedule", "consultation", "write_card", slots, has_candidates=True)
    with pytest.raises(ValueError):
        check_tool("schedule", "consultation", "write_card", slots)
    for payload in ({"slots": []}, {"child_id": "x"}):
        with pytest.raises(ValueError):
            check_tool("schedule", "consultation", "write_card", dict(slots, payload=payload), has_candidates=True)
    with pytest.raises(ValueError):
        check_tool("reply", "inquiry", "documents", {"query": {"child_id": "x"}})
    check_tool("reply", "inquiry", "write_card", {"kind": "reply_draft", "payload": {"text": "[TEST]"}})
    for key in ("org_id", "child_id", "purpose", "status", "version"):
        with pytest.raises(ValueError):
            check_tool("reply", "inquiry", "write_card",
                       {"kind": "reply_draft", "payload": {"text": "[TEST]", "evidence_ids": [{key: "x"}]}})
    with pytest.raises(ValueError):
        api.RoleResult(api.WorkItem(1, "inquiry"), cards=(api.CardDraft("consult_slots", "consultation", {}),))
    with pytest.raises(ValueError):
        api.WorkItem(1, "inquiry", (2, 1))


def test_hold_codes_match_shared_decisions():
    stops = (holds.date_conflict({"conflicts": [1]}), holds.tool_failure("calendar", TimeoutError()),
             holds.answer_gap({"conflict": True}), holds.photo_consent([{"id": 1, "consent_missing": True}]),
             holds.empty_close("", [], []), holds.classification({"risk_level": "urgent"}),
             holds.classification({"out_of_scope_kind": "[TEST]"}))
    assert list(api.HoldCode) == [*(stop.code for stop in stops), "H8"]


def test_staff_scope_and_incident_reject_other_organization(monkeypatch):
    conn, org, room = object(), uuid4(), uuid4()
    teacher = User(uuid4(), org, "teacher", None, "[TEST]", None, 1, True)
    check = Mock()
    monkeypatch.setattr(scope, "classroom_in_scope", check)
    today = datetime.now(KST).date()
    staff = build_scope(conn, org, teacher, classroom_id=room)
    check.assert_called_once_with(teacher, room, connection=conn)
    assert staff == api.Scope(org, room, teacher.id, today, teacher_id=teacher.id)
    for invalid in (replace(teacher, org_id=uuid4()), replace(teacher, is_active=False)):
        with pytest.raises(PermissionError):
            build_scope(conn, org, invalid, classroom_id=room)
    with pytest.raises(ValueError):
        api.Incident(uuid4(), uuid4(), "photo", uuid4(), 1, None, staff, "[TEST]")


def test_parent_scope_uses_guardian_and_request_checks(monkeypatch):
    conn, org, room, child, req = object(), uuid4(), uuid4(), uuid4(), uuid4()
    parent = User(uuid4(), org, "parent", None, "[TEST]", None, 1, True)
    target = dict(org_id=org, classroom_id=room, child_id=child)
    monkeypatch.setattr(scope, "child_in_scope", Mock(return_value=target))
    monkeypatch.setattr(scope, "request_in_scope", Mock(return_value=target))
    monkeypatch.setattr(scope, "classroom_in_scope", Mock())
    teacher = replace(parent, id=uuid4(), role="teacher")
    result = build_scope(conn, org, parent, classroom_id=room, child_id=child, request_id=req, teacher=teacher)
    assert (result.guardian_id, result.child_id, result.classroom_id) == (parent.id, child, room)
    assert result.teacher_id == teacher.id
    scope.classroom_in_scope.assert_called_once_with(teacher, room, connection=conn)
    scope.child_in_scope.assert_called_once_with(parent, child, connection=conn)
    scope.request_in_scope.assert_called_once_with(parent, req, connection=conn)
    with pytest.raises(PermissionError):
        build_scope(conn, org, parent, classroom_id=room)
    with pytest.raises(PermissionError):
        build_scope(conn, org, parent, classroom_id=uuid4(), child_id=child)
    with pytest.raises(PermissionError):
        build_scope(conn, org, parent, classroom_id=room, child_id=child, teacher=replace(teacher, org_id=uuid4()))
    scope.request_in_scope.return_value = dict(target, child_id=uuid4())
    with pytest.raises(PermissionError):
        build_scope(conn, org, parent, classroom_id=room, child_id=child, request_id=req)


def test_agent_design(monkeypatch):
    monkeypatch.delenv("AGENT_DESIGN", raising=False)
    assert load_settings().agent_design == "legacy"
    for value in ("legacy", "a"):
        monkeypatch.setenv("AGENT_DESIGN", value)
        assert load_settings().agent_design == value
    for value in ("", "A", "both"):
        monkeypatch.setenv("AGENT_DESIGN", value)
        with pytest.raises(ValueError, match="AGENT_DESIGN"):
            load_settings()


def test_owner_signatures_and_existing_functions():
    owners = get_type_hints(api.OwnerPorts)
    for key in ("store", "requests", "cards", "photos", "notes", "schedule", "reply"):
        for name, method in getmembers(owners[key], isfunction):
            if name.startswith("_"):
                continue
            args = list(signature(method).parameters)[1:]
            if name == "started_design":
                assert args == ["conn", "source_kind", "source_id"]
                assert get_args(get_type_hints(method)["return"]) == ("a", "legacy")
            elif name in ("prepare_care", "read_wish"):
                assert args[0] == "org_id"  # AI를 기다리는 동안 부른 쪽의 연결을 쥐지 않게 연결을 받지 않는다.
            elif name not in ("draft_daily_notes", "consult_prep", "summarize_consultation",
                              "forecast", "law_article", "draft_answer"):
                assert args[:2] == ["conn", "org_id"]
    for path, names in api.EXISTING_FUNCTIONS.items():
        assert all(callable(getattr(import_module(path), name)) for name in names)
    ports = api.OwnerPorts(**{key: Mock() for key in owners if key != "final_check"})
    results = (api.RoleResult(api.WorkItem(1, "photo")),)
    assert ports.final_check(Mock(spec=api.Incident), results) is results
