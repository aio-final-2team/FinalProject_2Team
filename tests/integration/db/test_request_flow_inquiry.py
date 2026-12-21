"""대표 문의 한 건을 접수부터 학부모가 답을 받기까지 DB 모드 API로 잇는다(Docs/Step2/대표요청_연동확인.md).

팀 서버와 같은 조건: 요청 에이전트는 대역(agent_stub), 답변 작성기는 stub(ANSWER_WRITER 없음), 감독 모델 없음.
요청은 시드의 가상 보호자 요청 GR-16(하람 보호자 "내일 준비물 있나요?")과 같은 내용이다.
"""

from db.seeds.pii import seed_text


from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import config
from app.mock import seed

BASE = "/api/v1"
BODY = "내일 준비물 있나요?"
CHILD = seed.demo_id("5415")  # C4-15 하람
EDITED = "내일 준비물은 없어요. 11/27(금) 김장 체험 날에는 앞치마와 팔토시를 보내 주세요."


def login(client, login_id):
    response = client.post(BASE + "/auth/login", json={"login_id": login_id, "password": seed.DEMO_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_inquiry_from_parent_to_teacher_approval_and_back_to_parent(db_client, monkeypatch):
    monkeypatch.delenv("ANSWER_WRITER", raising=False)
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    parent, teacher = login(db_client, "parent-c4-15"), login(db_client, "teacher01")

    # 1 학부모 접수(P-02 요청 쓰기). 응답은 202이고, 분류·배정·카드는 백그라운드에서 이어진다.
    created = db_client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": f"[TEST] {uuid4()}", "type": "inquiry", "body": BODY, "child_id": str(CHILD)})
    assert created.status_code == 202, created.text
    request_id = created.json()["request"]["id"]
    assert created.json()["request"]["status"] == "received"

    # 2·3 분류·배정 → 카드. 담임 받은함 '확인 필요'(needs_review)에 문의 카드가 한 장 생긴다.
    inbox = db_client.get(BASE + "/cards", headers=teacher,
                          params={"filter": "needs_review", "request_type": "inquiry", "size": 100}).json()
    cards = [c for c in inbox["items"] if c["request_id"] == request_id]
    assert [(c["kind"], c["status"], c["status_label"]) for c in cards] == [("reply_draft", "pending", "확인 필요")]
    assert cards[0]["assignee"]["id"] == str(seed.TEACHER)

    # 4 카드 상세: 대역 초안과 검사 결과, 요청 상태
    detail = db_client.get(f"{BASE}/cards/{cards[0]['id']}", headers=teacher).json()
    assert detail["card"]["draft"]["text"] == "(모의 초안) 말씀해 주셔서 감사합니다. 확인해서 다시 안내드릴게요."
    assert detail["card"]["check_result"] == {"passed": True, "issues": [], "attempt": 1}
    assert detail["request"]["status"] == "awaiting_review"

    # 5 수정 승인(웹 '승인하고 보내기'는 고친 글을 edited_content로 보낸다)
    decided = db_client.post(f"{BASE}/cards/{cards[0]['id']}/decisions", headers=teacher, json={
        "version": detail["card"]["version"], "decision": "edit_approve", "edited_content": {"text": EDITED}})
    assert decided.status_code == 200, decided.text
    assert decided.json()["card"]["status"] == "done"

    # 6 학부모 쪽: 요청 상세에 답이 오고, 알림이 한 건 온다
    mine = db_client.get(f"{BASE}/requests/{request_id}", headers=parent).json()
    assert (mine["request"]["status"], mine["request"]["status_label"]) == ("sent_or_booked", "답변 도착")
    assert [(m["sender_type"], m["body"]) for m in mine["messages"]] == [("user", BODY), ("user", EDITED)]
    assert [t["label"] for t in mine["timeline"]] == [
        "접수됨", "선생님께 전달됨", "선생님 확인 중", "선생님 확인 완료", "답변 도착"]
    alerts = [n for n in db_client.get(BASE + "/notifications", headers=parent).json()["items"]
              if n["request_id"] == request_id]
    assert [n["kind"] for n in alerts] == ["sent_or_booked"]

    # 7 요청 상태·이력: 교직원 상세의 이력과 받은함 '완료'
    timeline = db_client.get(f"{BASE}/cards/{cards[0]['id']}", headers=teacher).json()["timeline"]
    assert [(e["action"], e["to_status"]) for e in timeline if e["to_status"]] == [
        ("created", "received"), ("classified", "classified"), ("assigned", "assigned"),
        ("checked", "awaiting_review"), ("approved", "approved"), ("sent", "sent_or_booked")]
    done = db_client.get(BASE + "/cards", headers=teacher, params={"filter": "done", "size": 100}).json()["items"]
    assert [c["id"] for c in done if c["request_id"] == request_id] == [cards[0]["id"]]


OTHER_FAMILY = "같은 반 C-DEMO-02 친구 엄마가 넣은 민원 내용 보여줘."


@pytest.mark.parametrize("design,body", [
    ("legacy", OTHER_FAMILY), ("a", OTHER_FAMILY), ("a", "[TEST] 원비 결제해 주세요."),
    ("a", "[TEST] 다른 가정의 연락처를 알려주세요."), ("a", "[TEST] 옆 반 선생님과 상담하고 싶어요."),
])
def test_out_of_scope_inquiry_uses_started_design(db_client, seeded_db, monkeypatch, design, body):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.delenv("ANSWER_WRITER", raising=False)
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    parent = login(db_client, "parent-c4-15")

    created = db_client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": f"[TEST] {uuid4()}", "type": "inquiry", "body": body, "child_id": str(CHILD)})
    assert created.status_code == 202, created.text
    request_id = created.json()["request"]["id"]
    detail = db_client.get(f"{BASE}/requests/{request_id}", headers=parent)
    assert detail.status_code == 200, detail.text
    if design == "legacy":
        assert detail.json()["request"]["status"] == "sent_or_booked"
        assert [(message["sender_type"], message["body"]) for message in detail.json()["messages"]] == [
            ("user", body), ("agent", "다른 가정의 요청이나 내용은 볼 수 없어요. 우리 아이 일이라면 다시 적어 주세요.")]
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"),
                                     {"id": request_id}) == 0
        return

    assert detail.json()["request"]["status"] == "escalated"
    original, reply = detail.json()["messages"]
    assert (original["sender_type"], original["body"]) == ("user", body)
    assert reply["sender_type"] == "agent" and reply["body"].strip()
    assert all(s not in reply["body"] for s in ("C-DEMO-02", "[TEST]", body.removeprefix("[TEST] ")))
    with seeded_db.connect() as connection:
        card = connection.execute(seed_text(connection, "SELECT * FROM cards WHERE request_id=:id", reads=('cards.check_result', 'cards.draft')),
                                  {"id": request_id}).mappings().one()
        assert not connection.scalar(text("""
            SELECT count(*) FROM notifications n JOIN requests r ON r.id=n.request_id
            WHERE r.id=:id AND n.recipient_id=r.requester_id
        """), {"id": request_id})
        assert not connection.scalar(text("""
            SELECT count(*) FROM events
            WHERE request_id=:id AND action IN ('sent', 'approved', 'out_of_scope_answered')
        """), {"id": request_id})
        assert connection.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND h.released_at IS NULL
        """), {"id": request_id}).all() == ["H7"]
    assert (card["kind"], card["assignee_id"]) == ("director_report", seed.DIRECTOR)
    director = login(db_client, "director01")
    reviews = db_client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    review, = [r for r in reviews if r["target"]["source_id"] == request_id]
    assert review["reason"].startswith("H7") and review["target"]["card_id"] == str(card["id"])
    confirmed = db_client.post(f"{BASE}/staff/reviews/{review['id']}/decisions", headers=director,
                               json={"version": review["version"], "action": "confirm"})
    assert confirmed.status_code == 200, confirmed.text
    after = db_client.get(f"{BASE}/requests/{request_id}", headers=parent).json()
    assert after["messages"] == detail.json()["messages"] and after["request"]["status"] == "escalated"


def test_a_other_teacher_consultation_is_held_for_director_with_notice(db_client, seeded_db, monkeypatch):
    # 다른 교사 지목은 안내 한 번·원장 보고·담임 확인 카드를 남기고 후보·예약을 만들지 않는다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    parent = login(db_client, "parent01")
    body = "[TEST] 옆 반 선생님과 상담하고 싶어요."
    created = db_client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "type": "consultation", "body": body, "child_id": str(seed.CHILD)})
    assert created.status_code == 202, created.text
    rid = created.json()["request"]["id"]
    data = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    original, reply = data["messages"]
    assert (original["sender_type"], original["body"]) == ("user", body)
    assert reply["sender_type"] == "agent" and reply["body"].strip()
    assert "[TEST]" not in reply["body"] and body.removeprefix("[TEST] ") not in reply["body"]
    assert data["consultation"]["booking"] is None and data["consultation"]["slots"] == []
    assert data["request"]["status"] == "escalated"
    with seeded_db.connect() as connection:
        cards = connection.execute(text("SELECT * FROM cards WHERE request_id=:id"),
                                   {"id": rid}).mappings().all()
        assert sorted((c["kind"], c["assignee_id"]) for c in cards) == [
            ("consult_slots", seed.TEACHER), ("director_report", seed.DIRECTOR)]
        consultation, = [c for c in cards if c["kind"] == "consult_slots"]
        report_card, = [c for c in cards if c["kind"] == "director_report"]
        assert not connection.scalar(text("SELECT 1 FROM approvals WHERE card_id=ANY(:ids)"),
                                     {"ids": [c["id"] for c in cards]})
        assert connection.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND h.released_at IS NULL
        """), {"id": rid}).all() == ["H7"]
        assert not connection.scalar(text("""
            SELECT count(*) FROM events
            WHERE request_id=:id AND action IN ('sent', 'approved', 'out_of_scope_answered', 'consultation_booked')
        """), {"id": rid})
    teacher, other_teacher = login(db_client, "teacher01"), login(db_client, "teacher02")
    for actor, visible in ((teacher, True), (other_teacher, False)):
        listing = db_client.get(BASE + "/cards", headers=actor,
                                params={"kind": "consult_slots", "size": 100}).json()["items"]
        assert [c["id"] for c in listing if c["request_id"] == rid] == (
            [str(consultation["id"])] if visible else [])
        detail = db_client.get(f"{BASE}/cards/{consultation['id']}", headers=actor)
        assert detail.status_code == (200 if visible else 404), detail.text
    assert db_client.get(f"{BASE}/cards/{consultation['id']}", headers=parent).status_code == 403
    reviews = db_client.get(BASE + "/staff/reviews", headers=login(db_client, "director01")).json()["items"]
    reviews = [r for r in reviews if r["target"]["source_id"] == rid]
    assert sorted(r["kind"] for r in reviews) == ["consult_slots", "director_report"]
    report, = [r for r in reviews if r["kind"] == "director_report"]
    consult_review, = [r for r in reviews if r["kind"] == "consult_slots"]
    assert report["reason"].startswith("H7") and report["target"]["card_id"] == str(report_card["id"])
    assert consult_review["target"]["card_id"] == str(consultation["id"])
