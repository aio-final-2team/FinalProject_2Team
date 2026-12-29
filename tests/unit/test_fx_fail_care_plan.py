"""[TEST] A의 문의 도구 호출은 당사자·인용·업무와 원래의 호출 한도를 지킨다."""

from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.graphs.dispatch import dispatch
from agents.graphs.role_tools import Toolbox
from app.core.schedule import KST
from app.modules.orchestration.interfaces import CardDraft, Claim, Incident, RoleResult, Scope, WorkItem

PARENT, RID = uuid4(), uuid4()
SCOPE = Scope(uuid4(), uuid4(), PARENT, datetime.now(KST).date(), child_id=uuid4(), guardian_id=PARENT)
EVENT = Incident(SCOPE.org_id, RID, "request", RID, 8, "inquiry", SCOPE, "[TEST]")
QUESTION = "[TEST] 어제 신청한 귀가 시간이 궁금해요."
DAY = SCOPE.today - timedelta(days=1)
CALL = dict(tool="care", quote=QUESTION, args={"date": str(DAY)})


@pytest.fixture
def ports():
    ports = Mock()
    ports.transaction.side_effect = lambda: nullcontext(None)
    ports.final_check.side_effect = lambda event, group: group
    ports.store.register_items.side_effect = lambda *args: [uuid4() for _ in args[-1]]
    ports.store.claim.side_effect = lambda c, o, key, until: Claim(key, 1)
    ports.store.started_design.return_value = "a"
    ports.requests.get_request.return_value = dict(id=RID, org_id=SCOPE.org_id, classroom_id=SCOPE.classroom_id,
                                                   requester_id=PARENT, child_id=SCOPE.child_id, type="inquiry")
    ports.requests.messages.return_value = [dict(id=8, sender_role="parent", body=QUESTION, created_at=datetime.now(KST))]
    ports.requests.care.return_value = [dict(source="care_request", request_date=str(DAY),
                                            request_id=str(uuid4()), content="민감한 접수 글")]
    ports.reply.draft_answer.side_effect = lambda e, i, rows: RoleResult(i, (CardDraft("reply_draft", "inquiry", {}),))
    return ports


def test_repeated_lookup_and_irrelevant_instructions(ports):
    model = Mock()
    model.json.return_value = {"care_sources": [CALL, CALL, dict(CALL, tool="hold"), dict(CALL, tool="draft_answer")]}
    result, = dispatch(EVENT, ports, Claim(uuid4(), 1), lease_until=datetime.now(KST) + timedelta(minutes=5),
                       body=QUESTION, supervisor=model, parallel=False)
    assert model.json.call_count == 1
    assert "care_sources" in model.json.call_args.args[0]
    ports.requests.care.assert_called_once_with(None, SCOPE.org_id, SCOPE, DAY)
    rows = ports.reply.draft_answer.call_args.args[-1]
    assert len(rows) == 1 and "민감한 접수 글" not in str(rows)
    assert not result.holds and not result.reports


@pytest.mark.parametrize("scope", [replace(SCOPE, actor_id=uuid4()), replace(SCOPE, guardian_id=None),
                                   replace(SCOPE, child_id=uuid4()), replace(SCOPE, classroom_id=uuid4())])
def test_direct_lookup_cannot_change_parent_or_child(ports, scope):
    box = Toolbox(ports, replace(EVENT, scope=scope), WorkItem(1, "inquiry"), {})
    with pytest.raises(PermissionError):
        box.call("care", CALL["args"])
    ports.requests.care.assert_not_called()


@pytest.mark.parametrize("call", [
    dict(CALL, args={"date": "2026-02-30"}),
    dict(CALL, args={"date": str(DAY), "guardian_id": str(uuid4())}),
    dict(CALL, args={"date": ["어제"]}),
    dict(CALL, args=None), dict(CALL, quote="다른 질문"), dict(CALL, tool=["care"]),
    dict(CALL, args={"date": str(SCOPE.today + timedelta(days=1))}),
])
def test_unverified_read_uses_no_care_sources(ports, call):
    model = Mock()
    model.json.return_value = {"care_sources": [call]}
    dispatch(EVENT, ports, Claim(uuid4(), 1), lease_until=datetime.now(KST) + timedelta(minutes=5),
             body=QUESTION, supervisor=model, parallel=False)
    ports.requests.care.assert_not_called()
    assert ports.reply.draft_answer.call_args.args[-1] == []


def test_source_quote_is_only_for_its_assignment(ports):
    question = "[TEST] 준비물은요?"
    model = Mock()
    model.json.return_value = {"items": [dict(work_type="inquiry", quote=q) for q in (question, QUESTION)],
                               "care_sources": [CALL]}
    dispatch(EVENT, ports, Claim(uuid4(), 1), lease_until=datetime.now(KST) + timedelta(minutes=5),
             body=question + " " + QUESTION, supervisor=model, parallel=False)
    first, second = ports.reply.draft_answer.call_args_list
    assert not first.args[-1] and len(second.args[-1]) == 1
    ports.requests.care.assert_called_once()


def test_delayed_dispatch_uses_the_day_of_the_parent_message(ports):
    ports.requests.messages.return_value[0]["created_at"] = datetime.combine(DAY, datetime.min.time(), KST)
    model = Mock()
    asked_day = DAY - timedelta(days=1)
    model.json.return_value = {"care_sources": [dict(CALL, args={"date": str(asked_day)})]}
    dispatch(EVENT, ports, Claim(uuid4(), 1), lease_until=datetime.now(KST) + timedelta(minutes=5),
             body=QUESTION, supervisor=model, parallel=False, inputs={"asked_on": DAY})
    assert f"글이 온 날은 {DAY}" in model.json.call_args.args[0]
    ports.requests.care.assert_called_once_with(None, SCOPE.org_id, SCOPE, asked_day)


def test_legacy_request_cannot_use_a_lookup(ports):
    ports.store.started_design.return_value = "legacy"
    with pytest.raises(PermissionError):
        Toolbox(ports, EVENT, WorkItem(1, "inquiry"), {}).call("care", CALL["args"])
    ports.requests.care.assert_not_called()
