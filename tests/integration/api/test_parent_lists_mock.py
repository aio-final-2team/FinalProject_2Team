"""[TEST] 보호자 목록(M028)과 늦은 등원 확인(M011) 모의 저장소 회귀 시험이에요."""

from dataclasses import replace
from uuid import UUID, uuid4

from app.core import config
from app.mock import agent_reviews, seed, store
from tests.integration.api.helpers import BASE


def _make_consult(client, parent, body, mode=None):
    payload = {"client_request_id": str(uuid4()), "type": "consultation",
               "child_id": str(seed.CHILD), "body": body}
    if mode is not None:
        payload["consult_mode"] = mode
    res = client.post(f"{BASE}/requests", headers=parent, json=payload)
    assert res.status_code == 202, res.text
    return res.json()["request"]["id"]


def _list_by_id(client, parent):
    res = client.get(f"{BASE}/requests", headers=parent, params={"size": 100})
    assert res.status_code == 200, res.text
    return {item["id"]: item for item in res.json()["items"]}


def test_m028_consultation_mode_in_parent_list_across_lifecycle(client, parent, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=True))
    # 1) 예약 전 보호자가 고른 방식(video)이 목록에 보인다.
    rid_video = _make_consult(client, parent, "[TEST] 화상으로 상담하고 싶어요", mode="video")
    # 2) 다른 상담은 video로 신청했다가 담임이 대면으로 확정한다.
    rid_switched = _make_consult(client, parent, "[TEST] 처음엔 화상, 확정은 대면", mode="video")
    # 3) 일반 문의는 consult_mode 키를 생략한다.
    inquiry_res = client.post(f"{BASE}/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "type": "inquiry",
        "child_id": str(seed.CHILD), "body": "[TEST] 준비물 문의예요."})
    assert inquiry_res.status_code == 202
    rid_inquiry = inquiry_res.json()["request"]["id"]

    items = _list_by_id(client, parent)
    assert items[rid_video]["consult_mode"] == "video"
    assert items[rid_switched]["consult_mode"] == "video"
    assert "consult_mode" not in items[rid_inquiry]

    # 예약 확정(담임이 대면으로 변경)
    detail = client.get(f"{BASE}/requests/{rid_switched}", headers=parent).json()
    slot_id = detail["consultation"]["slots"][0]["id"]
    choose = client.post(f"{BASE}/requests/{rid_switched}/slot-choices", headers=parent, json={"slot_ids": [slot_id]})
    assert choose.status_code == 200, choose.text
    card = next(c for c in store.cards_of(UUID(rid_switched)) if c.kind == "consult_slots")
    booked = client.post(f"{BASE}/cards/{card.id}/bookings", headers=teacher,
                         json={"version": card.version, "slot_id": slot_id, "mode": "in_person"})
    assert booked.status_code == 200, booked.text

    after_book = _list_by_id(client, parent)[rid_switched]
    assert after_book["consult_mode"] == "in_person"
    assert after_book["consult_start"] is not None

    # 상담이 done(지난 상담/완료)으로 바뀌어도 시각과 방식이 계속 보인다.
    with store._lock:
        b = store.confirmed_booking_of(UUID(rid_switched))
        assert b is not None
        b.status = "done"
        store.get_request(UUID(rid_switched)).status = "completed"

    after_done = _list_by_id(client, parent)[rid_switched]
    assert after_done["consult_mode"] == "in_person"
    assert after_done["consult_start"] == after_book["consult_start"]


def test_m028_cancelled_consultation_shows_last_booked_mode_matching_detail(client, parent, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=True))

    def book_first_slot(rid, mode):
        detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
        proposed = [s for s in detail["consultation"]["slots"] if s["status"] == "proposed"]
        slot_id = proposed[0]["id"]
        choose = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slot_id]})
        assert choose.status_code == 200, choose.text
        card = next(c for c in store.cards_of(UUID(rid)) if c.kind == "consult_slots")
        booked = client.post(f"{BASE}/cards/{card.id}/bookings", headers=teacher,
                             json={"version": card.version, "slot_id": slot_id, "mode": mode})
        assert booked.status_code == 200, booked.text
        return booked.json()["booking"]["id"]

    # Case A: video 신청 -> in_person 확정 -> 취소(reschedule=False)
    rid_a = _make_consult(client, parent, "[TEST] 화상 신청 후 대면 확정 취소", mode="video")
    bid_a = book_first_slot(rid_a, "in_person")
    cancel_a = client.post(f"{BASE}/consultations/{bid_a}/cancel", headers=parent,
                           json={"reason": "[TEST] 일정 변경", "reschedule": False})
    assert cancel_a.status_code == 200, cancel_a.text
    item_a = _list_by_id(client, parent)[rid_a]
    detail_a = client.get(f"{BASE}/requests/{rid_a}", headers=parent).json()
    assert item_a["consult_start"] is None
    assert item_a["consult_mode"] == "in_person"
    assert detail_a["consultation"]["cancellations"][-1]["mode"] == "in_person"

    # Case B: 방식 미선택 신청 -> in_person 확정 -> video 변경 -> 취소(reschedule=False)
    rid_b = _make_consult(client, parent, "[TEST] 방식 미선택 후 화상 변경 취소", mode=None)
    bid_b = book_first_slot(rid_b, "in_person")
    patch_b = client.patch(f"{BASE}/consultations/{bid_b}/mode", headers=teacher, json={"mode": "video"})
    assert patch_b.status_code == 200, patch_b.text
    cancel_b = client.post(f"{BASE}/consultations/{bid_b}/cancel", headers=teacher,
                           json={"reason": "[TEST] 사정으로 취소", "reschedule": False})
    assert cancel_b.status_code == 200, cancel_b.text
    item_b = _list_by_id(client, parent)[rid_b]
    detail_b = client.get(f"{BASE}/requests/{rid_b}", headers=parent).json()
    assert item_b["consult_start"] is None
    assert item_b["consult_mode"] == "video"
    assert detail_b["consultation"]["cancellations"][-1]["mode"] == "video"

    # Case C: video 신청 -> in_person 확정 -> 다시 잡기(reschedule=True) -> video 재확정 -> 취소
    rid_c = _make_consult(client, parent, "[TEST] 다시 잡기 뒤 재취소", mode="video")
    bid_c1 = book_first_slot(rid_c, "in_person")
    resched = client.post(f"{BASE}/consultations/{bid_c1}/cancel", headers=parent,
                          json={"reason": "[TEST] 다른 시간 희망", "reschedule": True})
    assert resched.status_code == 200, resched.text
    mid_c = _list_by_id(client, parent)[rid_c]
    assert mid_c["status"] == "needs_info"
    assert mid_c["consult_start"] is None
    assert mid_c["consult_mode"] == "video"

    bid_c2 = book_first_slot(rid_c, "video")
    cancel_c2 = client.post(f"{BASE}/consultations/{bid_c2}/cancel", headers=parent,
                            json={"reason": "[TEST] 최종 취소", "reschedule": False})
    assert cancel_c2.status_code == 200, cancel_c2.text
    item_c = _list_by_id(client, parent)[rid_c]
    detail_c = client.get(f"{BASE}/requests/{rid_c}", headers=parent).json()
    assert item_c["consult_start"] is None
    assert item_c["consult_mode"] == "video"
    assert detail_c["consultation"]["cancellations"][-1]["mode"] == "video"


def test_m011_notice_review_keeps_full_masked_text_and_completes_on_confirm(client, parent, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    body = ("[TEST] 오늘 아침 병원 진료 때문에 10시 30분쯤 늦게 등원할 예정입니다. 연락처 010-9876-5432\n"
            "열은 없고 아침 식사는 집에서 하고 갑니다.")
    monkeypatch.setattr(store, "_mock_proposal", lambda _: dict(intent="notice", risk_level="normal", items=None))
    rid = client.post(f"{BASE}/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "type": "inquiry",
        "child_id": str(seed.CHILD), "body": body}).json()["request"]["id"]

    rows = client.get(f"{BASE}/staff/reviews", headers=teacher).json()["items"]
    row = next(r for r in rows if r["target"]["source_id"] == rid)
    assert len(row["request_preview"]) == 40
    assert "010-9876-5432" not in row["request_text"]
    assert "늦게 등원할 예정입니다." in row["request_text"]
    assert "열은 없고 아침 식사는 집에서 하고 갑니다." in row["request_text"]

    # 담임 확인 -> 보호자 화면 완료('선생님이 확인했어요')
    done = client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=teacher,
                       json={"version": row["version"], "action": "confirm"})
    assert done.status_code == 200, done.text
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]
    assert (detail["status"], detail["status_label"]) == ("completed", "선생님이 확인했어요")
    listed = _list_by_id(client, parent)[rid]
    assert (listed["status"], listed["status_label"]) == ("completed", "선생님이 확인했어요")


def test_m011_non_notice_review_returns_full_first_line_only(client, parent, teacher):
    body = "[TEST] 첫 번째 줄이 마흔 글자를 훌쩍 넘어가는 긴 상담 요청 내용입니다 확인 부탁드려요.\n비공개 두 번째 줄"
    req_res = client.post(f"{BASE}/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "type": "inquiry",
        "child_id": str(seed.CHILD), "body": body})
    assert req_res.status_code == 202
    rid = UUID(req_res.json()["request"]["id"])
    with store._lock:
        agent_reviews.add(seed.ORG, seed.CLASS_STAR, seed.TEACHER, "needs_info", "inquiry",
                          "inquiry", "request", rid, {"text": "[TEST] 확인 필요"})
    rows = client.get(f"{BASE}/staff/reviews", headers=teacher).json()["items"]
    row = next(r for r in rows if r["target"]["source_id"] == str(rid))
    assert len(row["request_preview"]) == 40
    assert row["request_text"] == body.split("\n")[0]
    assert "비공개 두 번째 줄" not in row["request_text"]
