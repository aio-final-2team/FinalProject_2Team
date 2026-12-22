"""[TEST] 저장 입구 호환과 전체 저장 뒤 내부 검토 전이를 확인해요."""
from inspect import signature
from unittest.mock import patch

import pytest

from agents.graphs import dispatch
from tests.unit.test_a_dispatch import EVENT, p as p, run


def test_save_keeps_five_arguments(p, monkeypatch):
    save = dispatch._save
    calls = []

    def boundary(ports, event, claim, result, inputs):
        calls.append(result.item)
        return save(ports, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", boundary)
    result, = run(p)
    assert calls == [result.item]
    assert list(signature(save).parameters) == ["ports", "event", "claim", "result", "inputs"]


@pytest.mark.parametrize("failed", [False, True])
def test_internal_transition_waits_for_all_saves(p, failed):
    req = dict(id=EVENT.source_id, org_id=EVENT.org_id, status="classified")
    p.requests.get_request.return_value = req
    p.requests.messages.return_value = [dict(id=EVENT.input_version, sender_role="parent")]
    complete = p.store.complete.side_effect
    seen = []

    def save(conn, org, claim, result):
        seen.append(result.item.work_type)
        if failed and result.item.work_type == "consultation":
            raise ConnectionError("[TEST] 저장 실패")
        return complete(conn, org, claim, result)

    def transition(*args, **kwargs):
        assert seen == ["inquiry", "consultation"]

    p.store.complete.side_effect = save
    with patch("app.modules.requests.events.set_status", side_effect=transition) as status:
        if failed:
            with pytest.raises(ExceptionGroup):
                run(p, triggers=("consultation",))
            status.assert_not_called()
        else:
            run(p, triggers=("consultation",))
            status.assert_called_once()


@pytest.mark.parametrize("latest,status", [(2, "classified"), (1, "awaiting_review"), (1, "rejected")])
def test_internal_transition_preserves_newer_input_and_status(p, latest, status):
    p.requests.get_request.return_value = dict(status=status)
    p.requests.messages.return_value = [dict(id=latest, sender_role="parent")]
    with patch("app.modules.requests.events.set_status") as change:
        run(p, triggers=("consultation",))
        change.assert_not_called()
