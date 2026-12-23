"""[TEST] 실행자 선점은 모델 도구 인자와 분리해 항목별로 전달해요."""

import json
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.graphs.role_tools import Toolbox
from app.modules.orchestration.interfaces import Claim, RoleResult, WorkItem
from tests.unit.test_a_dispatch import EVENT, p as p, run


@pytest.mark.parametrize("parallel", [False, True])
def test_each_care_item_receives_its_server_claim(p, parallel):
    seen = {}

    def review(conn, org, event, item, prepared=None):
        seen[item] = item.claim
        return RoleResult(item, needs_info=("[TEST] 돌봄 화면에서 확인해 주세요.",))

    p.notes.review_care.side_effect = review
    p.requests.get_request.return_value = dict(id=EVENT.source_id, status="received",
                                              missing_fields=(), updated_at=None)
    forged = Claim(uuid4(), 99)
    worker = Mock()
    worker.json.return_value = {"tool": "care", "args": {}}
    run(p, None, triggers=("medication", "pickup"), parallel=parallel, workers={"note": worker},
        inputs={"claims": {WorkItem(1, "medication"): forged, WorkItem(2, "pickup"): forged}})
    saved = {call.args[3].item: call.args[2] for call in p.store.complete.call_args_list}
    assert seen == saved and len(set(seen.values())) == 2
    assert forged not in seen.values()
    for call in worker.json.call_args_list:
        payload = json.loads(call.args[1])
        assert "claims" not in payload and payload["context"] == {}
        assert all(str(claim.dispatch_id) not in call.args[1] for claim in seen.values())


def test_model_cannot_supply_a_claim_as_tool_arguments(p):
    item = WorkItem(1, "pickup")
    box = Toolbox(p, EVENT, item, {"claims": {item: Claim(uuid4(), 1)}})
    with pytest.raises(ValueError, match="허용되지 않은 인자"):
        box.call("care", {"claim": str(uuid4())})
    p.notes.review_care.assert_not_called()
