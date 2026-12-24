"""[TEST] 상담 다시 잡기(12/24 QA): 바꾸는 이유·원래 시간, '맞는 시간 없음'의 글, 앞 상담이 선생님 카드에 이어진다."""

from datetime import datetime
from uuid import uuid4

from app.core.schedule import KST
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_cards import detail
from tests.integration.api.test_consultation_cancel import (cancel, cancel_backend, confirmed,  # noqa: F401 (자동 적용 대역)
                                                           consultation_backend)
from tests.integration.api.test_consultations import prepare


def test_parent_reschedule_reason_and_original_time_are_on_the_teacher_card(client, parent, teacher):
    """보호자가 시간을 바꾸면 선생님 카드에 원래 시간과 이유가 있고, 새 후보는 그 이유에 적은 때를 따른다."""
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    reason = "[TEST] 그날 회식이 잡혀서요 수요일 4시로 바꿀 수 있을까요"
    assert cancel(client, parent, bid, reason, reschedule=True).status_code == 200
    card = detail(client, teacher, cid)
    assert [(c["reason"], c["cancelled_by"], c["rescheduled"], c["period"]["start"]) for c in card["cancellations"]] == [
        (reason, "parent", True, card["cancellations"][0]["period"]["start"])]
    assert datetime.fromisoformat(card["cancellations"][0]["period"]["start"]) == datetime.fromisoformat(slots[0]["period"]["start"])
    fresh = [s for s in client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
             if s["status"] == "proposed"]
    first = datetime.fromisoformat(fresh[0]["period"]["start"]).astimezone(KST)
    assert (first.weekday(), first.hour) == (2, 16)


def test_none_fit_words_are_on_the_teacher_card(client, parent, teacher):
    """'맞는 시간이 없어요'로 적은 글이 선생님 카드에 보인다. 카드에는 처음 글만 있던 것."""
    rid, cid, _ = prepare(client, parent, teacher)
    wish = "[TEST] 수요일 4시요 그때밖에 안돼요"
    sent = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"none_fit": True, "preferred_times": wish})
    assert sent.status_code == 200, sent.text
    assert detail(client, teacher, cid)["parent_wish"]["text"] == wish


def test_new_request_after_cancel_carries_the_earlier_consultation(client, parent, teacher):
    """선생님이 취소한 상담을 보호자가 이어서 다시 신청하면 새 카드에 앞 신청 글과 취소 이유가 함께 온다."""
    rid, cid, bid, _ = confirmed(client, parent, teacher)
    assert cancel(client, teacher, bid, "[TEST] 개학 뒤 다시 잡고 싶어요").status_code == 200
    again = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "consultation",
        "body": "[TEST] 네 그럼 1월 5일 화요일 4시반 어떠세요?", "previous_request_id": rid})
    assert again.status_code == 202, again.text
    new = again.json()["request"]["id"]
    rows = client.get(BASE + "/cards", headers=teacher, params={"size": 100}).json()["items"]
    card = detail(client, teacher, next(r["id"] for r in rows if r["request_id"] == new and r["kind"] != "director_report"))
    earlier = card["previous_request"]
    assert (earlier["id"], earlier["body"]) == (rid, "[TEST] 친구 관계 상담")
    assert [c["reason"] for c in earlier["cancellations"]] == ["[TEST] 개학 뒤 다시 잡고 싶어요"]
    assert detail(client, teacher, cid)["previous_request"] is None
