"""[TEST] 보호자가 고른 상담 시간(chosen_slots)이 확정·방식 변경·덧붙이기·취소 뒤에도 남고, 다시 잡으면 새로 바뀌는지 확인해요."""

from tests.integration.api.helpers import BASE
from tests.integration.api.test_consultation_cancel import cancel_backend as cancel_backend  # 방식 바꾸기·취소도 같은 판으로
from tests.integration.api.test_consultations import book, choose, consultation_backend as consultation_backend, prepare


def test_chosen_slots_persist_after_booking_mode_change_followup_cancel_and_reset_on_reschedule(
    client, parent, teacher, consultation_backend
):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:2]).status_code == 200

    # 확정 전에도 chosen_slots에 2개가 들어 있다.
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert [s["id"] for s in before["chosen_slots"]] == [s["id"] for s in slots[:2]]

    # 담임이 1개를 확정하면 slots는 기존처럼 확정 1개만 남지만, chosen_slots는 2개 그대로 남는다.
    booked_resp = book(client, teacher, cid, slots[0])
    assert booked_resp.status_code == 200, booked_resp.text
    booking_id = booked_resp.json()["booking"]["id"]
    after_book = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert [s["id"] for s in after_book["slots"]] == [slots[0]["id"]]
    assert [s["id"] for s in after_book["chosen_slots"]] == [s["id"] for s in slots[:2]]

    # 방식 바꾸기(대면 → 화상) 뒤에도 chosen_slots 2개 유지.
    mode_resp = client.patch(f"{BASE}/consultations/{booking_id}/mode", headers=teacher, json={"mode": "video"})
    assert mode_resp.status_code == 200, mode_resp.text
    after_mode = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert after_mode["booking"]["mode"] == "video"
    assert [s["id"] for s in after_mode["chosen_slots"]] == [s["id"] for s in slots[:2]]

    # 보호자가 글을 덧붙여도 chosen_slots 2개 유지.
    msg_resp = client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 화상 링크 미리 확인해요"})
    assert msg_resp.status_code in (200, 201, 202), msg_resp.text
    after_msg = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert [s["id"] for s in after_msg["chosen_slots"]] == [s["id"] for s in slots[:2]]

    # 다시 잡기(reschedule=True): 새 후보가 열렸고 아직 선택 전이므로 chosen_slots는 빈 목록.
    resched = client.post(
        f"{BASE}/consultations/{booking_id}/cancel",
        headers=teacher,
        json={"reason": "[TEST] 다른 날로 다시 잡아요", "reschedule": True},
    )
    assert resched.status_code == 200, resched.text
    reopened = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert reopened["booking"] is None
    assert "chosen_slots" not in reopened
    new_slots = [s for s in reopened["slots"] if s["status"] == "proposed"]
    assert len(new_slots) >= 2

    # 새 후보 2개 선택 → 1개 확정 → chosen_slots가 새 2개로 갱신.
    assert choose(client, parent, rid, new_slots[:2]).status_code == 200
    rebooked_resp = client.post(
        f"{BASE}/cards/{cid}/bookings",
        headers=teacher,
        json={"version": client.get(f"{BASE}/cards/{cid}", headers=teacher).json()["card"]["version"], "slot_id": new_slots[0]["id"]},
    )
    assert rebooked_resp.status_code == 200, rebooked_resp.text
    rebooked_id = rebooked_resp.json()["booking"]["id"]
    after_rebook = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert [s["id"] for s in after_rebook["chosen_slots"]] == [s["id"] for s in new_slots[:2]]

    # 취소(reschedule=False) 뒤에도 보호자가 마지막으로 골랐던 2개는 남는다.
    cancel_resp = client.post(
        f"{BASE}/consultations/{rebooked_id}/cancel",
        headers=teacher,
        json={"reason": "[TEST] 일정 사정으로 취소해요", "reschedule": False},
    )
    assert cancel_resp.status_code == 200, cancel_resp.text
    after_cancel = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]
    assert after_cancel["booking"] is None
    assert [s["id"] for s in after_cancel["chosen_slots"]] == [s["id"] for s in new_slots[:2]]
