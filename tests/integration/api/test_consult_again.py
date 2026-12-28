"""[TEST] 상담 다시 잡기(12/24 QA): 바꾸는 이유·원래 시간, '맞는 시간 없음'의 글, 앞 상담이 선생님 카드에 이어진다."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.core.schedule import KST
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_cards import detail
from tests.integration.api.test_consultation_cancel import (cancel, cancel_backend, confirmed,  # noqa: F401 (자동 적용 대역)
                                                           consultation_backend)
from tests.integration.api.test_consultations import prepare


def test_parent_reschedule_reason_and_original_time_are_on_the_teacher_card(client, parent, teacher):
    """보호자가 시간을 바꾸면 선생님 카드에 원래 시간과 이유가 있다."""
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    reason = "[TEST] 그날 회식이 잡혀서요 수요일 4시로 바꿀 수 있을까요"
    assert cancel(client, parent, bid, reason, reschedule=True).status_code == 200
    card = detail(client, teacher, cid)
    assert [(c["reason"], c["cancelled_by"], c["rescheduled"]) for c in card["cancellations"]] == [(reason, "parent", True)]
    assert datetime.fromisoformat(card["cancellations"][0]["period"]["start"]) == datetime.fromisoformat(slots[0]["period"]["start"])


@pytest.mark.parametrize("reason", [
    "[TEST] 회사 일정이 생겼어요",
    "[TEST] 수요일에 일이 생겨서 못 가요",
    "[TEST] 수요일 4시에 병원 예약이 있어요",
    "[TEST] 화요일은 안 되고 수요일 4시가 좋아요",
    "[TEST] 그날 회식이 잡혀서요 수요일 4시로 바꿀 수 있을까요",
])
def test_reschedule_reason_is_not_read_as_a_wish(client, parent, teacher, monkeypatch, reason):
    """바꾸는 이유는 선생님이 읽는 글이라 희망 시간 읽기에 넣지 않는다(API 3.70). 안 되는 때를 원하는 때로 읽던 것.
    새 후보는 처음 희망으로 고르고, 원하는 때는 보호자가 '맞는 시간이 없어요'에 적는다."""
    from app.modules.consultations import slots as timetable
    seen = []
    for name in ("fallback_preference", "read_preference"):
        real = getattr(timetable, name)
        monkeypatch.setattr(timetable, name, lambda value, *a, _real=real, **k: (seen.append(value), _real(value, *a, **k))[1])
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    assert cancel(client, parent, bid, reason, reschedule=True).status_code == 200
    assert not [v for v in seen if v and reason.removeprefix("[TEST] ") in str(v)]
    fresh = [s for s in client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
             if s["status"] == "proposed"]
    assert len(fresh) == 3 and slots[0]["period"]["start"] not in {s["period"]["start"] for s in fresh}
    assert detail(client, teacher, cid)["cancellations"][-1]["reason"] == reason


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
