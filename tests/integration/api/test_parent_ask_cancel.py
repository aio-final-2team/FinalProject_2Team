"""[TEST] 보호자 말로 취소 의도(cancel) 검증: 자동 덧붙이기 금지, urgent·chosen 우선, 기본 응답 호환."""

from datetime import date

import pytest

from app.core import parent_ask
from app.mock import seed
from tests.integration.api.test_parent_ask import URL, outside as outside

TODAY = date(2026, 12, 30)


@pytest.mark.parametrize("kind", ["medication", "pickup", "consultation", "any"])
def test_cancel_intent_passes_through_and_suppresses_add_and_inquiry(client, parent, outside, kind):
    """[TEST] AI가 cancel을 내면 adds_to_sent는 False, inquiry send는 억제하고 cancel을 돌려줘요."""
    outside.answer = {
        "look": [],
        "send": {"type": "inquiry", "date": None},
        "adds_to_sent": True,
        "cancel": kind,
        "risk_level": "normal",
    }
    res = client.post(
        URL,
        headers=parent,
        json={
            "child_id": str(seed.CHILD),
            "text": "[TEST] 아까 그거 취소해 주세요",
            "just_sent": {"type": "pickup", "text": "[TEST] 오늘 할머니 하원", "dates": [TODAY.isoformat()]},
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["cancel"] == kind
    assert body.get("adds_to_sent", False) is False
    assert body["send"] is None


def test_cancel_absent_keeps_existing_response_shape(client, parent, outside):
    """[TEST] cancel이 없거나 null이면 응답 JSON에 cancel 키가 없어요."""
    for val in (None, "invalid"):
        answer = {"look": [], "send": None, "risk_level": "normal"}
        if val is not None:
            answer["cancel"] = val
        outside.answer = answer
        res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 취소한 거 아니죠?"})
        assert res.status_code == 200, res.text
        assert "cancel" not in res.json()


def test_urgent_and_chosen_override_cancel():
    """[TEST] 급한 신호나 확인 카드에서 이미 고른 종류는 cancel보다 우선해요."""
    urgent = parent_ask.validate(
        {"look": [], "send": {"type": "inquiry", "date": None}, "cancel": "medication", "risk_level": "urgent"},
        TODAY,
    )
    assert "cancel" not in urgent
    assert urgent["risk_level"] == "urgent"
    assert urgent["send"]["type"] == "inquiry"

    chosen = parent_ask.validate(
        {"look": [], "send": {"type": "medication", "date": None}, "cancel": "medication", "risk_level": "normal"},
        TODAY,
        chosen="medication",
    )
    assert "cancel" not in chosen
    assert chosen["send"]["type"] == "medication"
