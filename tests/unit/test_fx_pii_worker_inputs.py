"""[TEST] 묶음 문의의 워커 입력과 검색어를 가리고 원문 위치는 유지한다."""

import json
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from agents.graphs.dispatch import dispatch
from app.core.field_crypto import encrypt
from app.modules.orchestration.interfaces import Claim
from tests.unit.test_fx_fail_care_plan import EVENT, RID, ports as ports


@pytest.mark.parametrize("mode", ["model", "fixed", "verified_read"])
def test_group_body_and_search_names_stay_local(ports, mode):
    conn = Mock()
    conn.execute.return_value.all.return_value = [(encrypt("참새", field="children.display_name"), False)]
    ports.transaction.side_effect = lambda: nullcontext(conn)
    pieces = ("[TEST] 참새와 겨울방학에 만나요.", "시작하는 날은요?")
    body = " ".join(pieces)
    planner = Mock()
    proposal = dict(items=[dict(quote=q, work_type="inquiry") for q in pieces])
    if mode == "verified_read":
        proposal["care_sources"] = [dict(tool="care", quote=pieces[0], args={"date": str(EVENT.scope.today)})]
    planner.json.return_value = proposal
    ports.reply.documents.return_value = []
    worker = Mock()
    worker.json.return_value = dict(tool="documents", args=dict(doc_type="notice", query="참새와 겨울방학"))
    kwargs = {"workers": {"reply": worker}} if mode == "model" else {}
    dispatch(EVENT, ports, Claim(RID, 1), lease_until=None, body=body,
             supervisor=planner, parallel=False, **kwargs)
    if mode == "model":
        assert worker.json.call_count
        payload = json.loads(worker.json.call_args_list[0].args[1])
        assert "⟪" in payload["body"] and "⟫와 겨울방학" in payload["body"]
        assert "참새" not in str(worker.json.call_args_list)
    else:
        assert ports.reply.documents.call_count
    assert "참새" not in str(ports.reply.documents.call_args_list)
    assert "겨울방학" in str(ports.reply.documents.call_args_list)
    if mode == "verified_read":
        # 로컬 인용 검증에는 원문을 써서 검증된 개인 자료 조회를 잃지 않는다.
        ports.requests.care.assert_called_once()
    registered = ports.store.register_items.call_args_list[0].args[-1]
    assert [body[slice(*item.evidence_span)] for item in registered] == list(pieces)
    assert body == " ".join(pieces)
