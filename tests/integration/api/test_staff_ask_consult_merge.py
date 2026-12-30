"""[TEST] 판단 필요(uncertain) 상담도 AskV2 ConsultRow의 조회·권한·검토 확인·확정 흐름이 모두 통과하는지 확인해요."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE


@pytest.fixture(params=["mock", "db"])
def merge_backend(request, monkeypatch, _reset_store):
    mode = request.param
    if mode == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.accounts import accounts, refresh_tokens
        from app.modules.cards import card_views, cards
        from app.modules.consents import consents
        from app.modules.consultations import cancellation, reminders, video
        from app.modules.memories import memories
        from app.modules.notifications import notifications
        from app.modules.requests import requests as reqs
    else:
        from app.mock import (
            accounts, card_views, cards, consents,
            consultation_cancellation as cancellation, consultation_reminders as reminders,
            consultation_video as video, memories, notifications, refresh_tokens,
            request_actions as reqs,
        )
        users = store
    for name, module in dict(
        users=users, accounts=accounts, refresh_tokens=refresh_tokens,
        cards=cards, card_views=card_views, consents=consents,
        request_actions=reqs, memories=memories, notifications=notifications,
        consultation_cancellation=cancellation, consultation_reminders=reminders,
        consultation_video=video,
    ).items():
        monkeypatch.setattr(backend, name, module)
    return mode


def test_uncertain_consultation_passes_all_consult_row_checks_and_books(
    merge_backend, client, parent, teacher
):
    created = client.post(
        f"{BASE}/requests",
        headers=parent,
        json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "consultation", "body": "[TEST] 판단 필요 상담 확정"},
    )
    assert created.status_code == 202, created.text
    rid = created.json()["request"]["id"]
    slots = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert slots

    if merge_backend == "mock":
        store.state().requests[UUID(rid)].risk_level = "uncertain"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET risk_level='uncertain' WHERE id=:rid"), {"rid": rid})

    chosen = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slots[0]["id"]]})
    assert chosen.status_code == 200, chosen.text

    # 1) loadAskCards의 filter=uncertain에 consult_slots 카드가 온다
    uncertain = client.get(f"{BASE}/cards?filter=uncertain&size=100&page=1", headers=teacher).json()["items"]
    slot_card = next(c for c in uncertain if c["request_id"] == rid and c["kind"] == "consult_slots")
    cid = slot_card["id"]

    # 2) ConsultRow의 detail 조회
    detail = client.get(f"{BASE}/cards/{cid}", headers=teacher)
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert d["card"]["kind"] == "consult_slots"
    assert d["card"]["status"] == "pending"
    assert d["card"]["my_turn"] is True
    assert d["request"]["status"] == "awaiting_review"
    assert len(d["parent_choices"]) == 1

    # 3) ConsultRow의 mine 조회(assignee=me&kind=consult_slots)에 판단 필요 카드도 포함되고 버전·선택 수가 맞다
    mine = client.get(f"{BASE}/cards?assignee=me&kind=consult_slots&page=1&size=100", headers=teacher)
    assert mine.status_code == 200, mine.text
    found = next((c for c in mine.json()["items"] if c["id"] == cid), None)
    assert found is not None, "판단 필요 상담 카드가 assignee=me&kind=consult_slots 목록에 포함돼야 해요"
    assert found["version"] == d["card"]["version"]
    assert found["assignee"]["id"] == str(seed.TEACHER)
    assert found["parent_choice_count"] == 1

    # 4) ConsultRow의 staff/reviews 조회에 이 consult_slots 카드를 막는 선행 검토가 없다
    reviews = client.get(f"{BASE}/staff/reviews?page=1&size=100", headers=teacher)
    assert reviews.status_code == 200, reviews.text
    assert not any(r["target"]["card_id"] == cid for r in reviews.json()["items"])

    # 5) 확정 버튼 API 호출 성공
    booked = client.post(
        f"{BASE}/cards/{cid}/bookings",
        headers=teacher,
        json={"version": d["card"]["version"], "slot_id": d["parent_choices"][0]["slot_id"]},
    )
    assert booked.status_code == 200, booked.text
