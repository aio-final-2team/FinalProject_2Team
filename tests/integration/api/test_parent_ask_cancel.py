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


def test_urgent_keeps_cancel_and_send_while_chosen_overrides_cancel():
    """[TEST] #2: 급한 글에 취소가 섞이면 전화 안내·긴급 문의(send)와 cancel을 모두 유지하고 adds_to_sent는 막아요.
    확인 카드에서 이미 고른 종류(chosen)는 cancel보다 우선해요."""
    urgent = parent_ask.validate(
        {
            "look": [],
            "send": {"type": "inquiry", "date": None},
            "adds_to_sent": True,
            "cancel": "medication",
            "risk_level": "urgent",
        },
        TODAY,
        just_sent={"type": "medication", "text": "[TEST] 감기약", "dates": [TODAY], "teacher_asked": False},
    )
    assert urgent["cancel"] == "medication"
    assert urgent["risk_level"] == "urgent"
    assert urgent["send"] == {"type": "inquiry", "date": None}
    assert urgent.get("adds_to_sent", False) is False

    urgent_implicit = parent_ask.validate(
        {"look": [], "send": None, "adds_to_sent": True, "cancel": "medication", "risk_level": "urgent"},
        TODAY,
        just_sent={"type": "medication", "text": "[TEST] 감기약", "dates": [TODAY], "teacher_asked": False},
    )
    assert urgent_implicit["cancel"] == "medication"
    assert urgent_implicit["send"] == {"type": "inquiry", "date": None}
    assert urgent_implicit.get("adds_to_sent", False) is False

    chosen = parent_ask.validate(
        {"look": [], "send": {"type": "medication", "date": None}, "cancel": "medication", "risk_level": "normal"},
        TODAY,
        chosen="medication",
    )
    assert "cancel" not in chosen
    assert chosen["send"]["type"] == "medication"


def test_cancel_and_new_care_request_pass_through_together():
    """[TEST] #8: 취소와 새 하원·투약 부탁이 한 글에 있으면 cancel과 send를 둘 다 돌려줘요."""
    both = parent_ask.validate(
        {
            "look": [],
            "send": {"type": "pickup", "date": TODAY.isoformat(), "care": {"pickup_relation": "할머니"}},
            "adds_to_sent": False,
            "cancel": "medication",
            "risk_level": "normal",
        },
        TODAY,
        text="[TEST] 아까 약 취소하고 대신 오늘 4시에 할머니가 데리러 가요",
    )
    assert both["cancel"] == "medication"
    assert both["send"]["type"] == "pickup"
    assert both["send"]["care"] == {"pickup_relation": "할머니"}
    assert both.get("adds_to_sent", False) is False


def test_request_list_exposes_copied_from_for_sibling_copies(client, parent):
    """[TEST] #1: 형제 복사본 요청(care_detail.copied_from)이 목록 응답에 copied_from으로 내려와요."""
    from uuid import uuid4
    from app.mock import store

    today = store.now().date()  # 지난 날은 접수하지 않으니 박힌 TODAY 대신 돌리는 날을 써요
    origin = uuid4()
    res = client.post(
        "/api/v1/requests",
        headers=parent,
        json={
            "client_request_id": f"test-copy-{origin}",
            "type": "medication",
            "body": "[TEST] 형제 복사 약",
            "child_id": str(seed.CHILD),
            "care_date": today.isoformat(),
        },
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    with store._lock:
        for req in store.state().requests.values():
            if str(req.id) == rid:
                req.care_detail["copied_from"] = str(origin)
    listed = client.get("/api/v1/requests?size=100", headers=parent)
    assert listed.status_code == 200, listed.text
    hit = next(item for item in listed.json()["items"] if item["id"] == rid)
    assert hit.get("copied_from") == str(origin)
