"""[TEST] 설계 A의 원비·환불 요청은 원장 답장 카드로 간다."""

from sqlalchemy import text
import pytest

from app.mock import seed
from app.modules.orchestration import entry
from app.modules.consultations import ports as consultation_ports
from app.modules.requests import commands as request_commands, requests as request_module
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_reply import run_all
from tests.integration.db.test_request_lock_timeout import cards_of, queued
from tests.integration.db.test_cards import auth
from tests.integration.db.test_consultations import future_day


class RefundProposal:
    def __init__(self, **fields):
        self.fields = fields

    def json(self, system, user):
        return {"topic_key": "fee", "out_of_scope_kind": "payment", "intent": "ask", "urgency": "normal",
                **self.fields}


class ConsultationFeeProposal:
    def json(self, system, user):
        body = "원비 때문에 상담하고 싶어요"
        item = {"work_type": "consultation", "quote": body, "topic_key": "fee",
                "out_of_scope_kind": "payment", "intent": "ask", "urgency": "normal"}
        return {**item, "items": [item]}


class SelectedInquiryFeeComplaintProposal:
    def __init__(self, body="[TEST] 원비 환불해 주세요."):
        self.body = body

    def json(self, system, user):
        item = {"work_type": "complaint", "quote": self.body, "topic_key": "fee",
                "out_of_scope_kind": "payment", "intent": "ask", "urgency": "normal"}
        return {"topic_key": "other", "out_of_scope_kind": None, "intent": "ask", "urgency": "normal",
                "items": [item]}


class FollowupProposal:
    def __init__(self, quote, *, work_type="inquiry", intent="ask", payment=True):
        self.quote, self.work_type, self.intent, self.payment = quote, work_type, intent, payment

    def json(self, system, user):
        fee_item = self.work_type == "complaint" and "환불" in self.quote
        return {"topic_key": "fee" if self.payment else "other",
                "out_of_scope_kind": "payment" if self.payment else None,
                "intent": self.intent, "urgency": "normal",
                "items": [{"work_type": self.work_type, "quote": self.quote,
                           "topic_key": "fee" if fee_item else "other",
                           "out_of_scope_kind": "payment" if fee_item else None,
                           "intent": self.intent, "urgency": "normal"}]}


def append_parent_message(db_client, rid, body):
    result = db_client.post(f"/api/v1/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": body})
    assert result.status_code == 201, result.text


def active_cards(seeded_db, rid):
    return [card for card in cards_of(seeded_db, rid) if card["status"] in ("pending", "in_review", "unassigned")]


def fee_notice_count(seeded_db, rid):
    with seeded_db.connect() as conn:
        return conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid "
                                "AND detail->>'scope_notice_kind'='fee'"), dict(rid=rid))


def observe_worker(monkeypatch):
    calls, worker = [], entry.run_worker

    def capture(ports, event, items, *args, **kwargs):
        calls.extend((item.work_type, part) for item, part, _ in items)
        return worker(ports, event, items, *args, **kwargs)

    monkeypatch.setattr(entry, "run_worker", capture)
    return calls


def run_fee_consultation(seeded_db, monkeypatch, *, fail_report=False):
    switch(monkeypatch, "a")
    body = "원비 때문에 상담하고 싶어요"
    rid, _ = queued("[TEST] " + body, kind="consultation")
    with seeded_db.connect() as conn:
        req = request_commands.get_request(conn, seed.ORG, rid)
        candidates = consultation_ports.available(conn, seed.ORG, req, seed.TEACHER, future_day(), {})
    assert candidates
    monkeypatch.setattr(request_module, "_slot_candidates", lambda *args: candidates)
    if fail_report:
        save_review = entry.cards.save_review

        def fail_director_report(conn, org_id, dispatch_id, draft, **kwargs):
            if draft.kind == "director_report":
                raise RuntimeError("[TEST] 보고 저장 실패")
            return save_review(conn, org_id, dispatch_id, draft, **kwargs)

        monkeypatch.setattr(entry.cards, "save_review", fail_director_report)
    run_all(seeded_db, rid, ConsultationFeeProposal())
    return rid


@pytest.mark.parametrize("body", [
    "[TEST] 환불해 주세요.",
    "[TEST] 차분히 문의드려요. 낸 원비를 환불해 주실 수 있나요?",
    "[TEST] 이번 달 원비 납부일이 언제예요?",
    "[TEST] 원비 카드로 결제해 주세요.",
], ids=["angry_refund", "calm_refund", "due_date", "payment_request"])
def test_refund_creates_director_owned_empty_reply_without_answer_ai(seeded_db, monkeypatch, body):
    switch(monkeypatch, "a")
    rid, _ = queued(body)
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))

    run_all(seeded_db, rid, RefundProposal())

    cards = cards_of(seeded_db, rid)
    assert [(card["kind"], card["assignee_id"], card["draft"].get("text", "")) for card in cards] == [
        ("reply_draft", seed.DIRECTOR, "")]
    with seeded_db.connect() as conn:
        notices = conn.execute(text("""
            SELECT m.body,e.detail->>'scope_notice_kind' FROM request_messages m
            JOIN events e ON e.request_id=m.request_id AND e.detail->>'message_id'=m.id::text
            WHERE m.request_id=:rid AND e.detail ? 'scope_notice_kind'
        """), dict(rid=rid)).all()
        assert notices == [("원비·환불 문의는 원장님이 직접 답해 드릴게요.", "fee")]


def test_selected_inquiry_with_fee_complaint_creates_one_director_reply(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 환불해 주세요.", kind="inquiry")
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))

    run_all(seeded_db, rid, SelectedInquiryFeeComplaintProposal("[TEST] 환불도 해 주세요."))

    cards = cards_of(seeded_db, rid)
    assert [(card["kind"], card["assignee_id"], card["draft"].get("text", "")) for card in cards] == [
        ("reply_draft", seed.DIRECTOR, "")]
    with seeded_db.connect() as conn:
        notices = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid "
                                   "AND detail->>'scope_notice_kind'='fee'"), dict(rid=rid))
        assert notices == 1


def test_fee_followup_before_reply_keeps_fee_and_answers_only_new_question(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 환불해 주세요.", kind="inquiry")
    run_all(seeded_db, rid, RefundProposal())
    append_parent_message(db_client, rid, "[TEST] 준비물은 뭐예요?")
    answer_calls = observe_worker(monkeypatch)

    run_all(seeded_db, rid, FollowupProposal("[TEST] 준비물은 뭐예요?"))

    current = active_cards(seeded_db, rid)
    assert sorted((card["kind"], card["assignee_id"]) for card in current) == [
        ("reply_draft", seed.DIRECTOR), ("reply_draft", seed.TEACHER)]
    assert fee_notice_count(seeded_db, rid) == 1
    called = "\n".join(part for _, part in answer_calls)
    assert "준비물은 뭐예요?" in called and "원비 환불해 주세요" not in called


def test_fee_followup_thanks_keeps_director_card(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 환불해 주세요.", kind="inquiry")
    run_all(seeded_db, rid, RefundProposal())
    append_parent_message(db_client, rid, "[TEST] 감사합니다.")

    run_all(seeded_db, rid, FollowupProposal("[TEST] 감사합니다.", intent="notice"))

    current = active_cards(seeded_db, rid)
    assert len(current) == 1 and current[0]["kind"] == "reply_draft"
    assert current[0]["assignee_id"] == seed.DIRECTOR
    assert fee_notice_count(seeded_db, rid) == 1


def test_new_refund_after_answered_question_routes_only_refund_to_director(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 준비물은 뭐예요?", kind="inquiry")
    run_all(seeded_db, rid, FollowupProposal("[TEST] 준비물은 뭐예요?", payment=False))
    first, = active_cards(seeded_db, rid)
    sent = db_client.post(f"/api/v1/cards/{first['id']}/decisions", headers=auth(seed.TEACHER),
                          json={"version": first["version"], "decision": "edit_approve",
                                "edited_content": {"text": "[TEST] 물통을 챙겨 주세요."}})
    assert sent.status_code == 200, sent.text
    append_parent_message(db_client, rid, "[TEST] 환불도 해 주세요.")

    run_all(seeded_db, rid, SelectedInquiryFeeComplaintProposal())

    current = active_cards(seeded_db, rid)
    assert len(current) == 1 and current[0]["kind"] == "reply_draft"
    assert current[0]["assignee_id"] == seed.DIRECTOR


def test_new_question_after_director_answer_does_not_reopen_fee_card(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 환불해 주세요.", kind="inquiry")
    run_all(seeded_db, rid, RefundProposal())
    fee_card, = active_cards(seeded_db, rid)
    sent = db_client.post(f"/api/v1/cards/{fee_card['id']}/decisions", headers=auth(seed.DIRECTOR),
                          json={"version": fee_card["version"], "decision": "edit_approve",
                                "edited_content": {"text": "[TEST] 확인한 뒤 연락드리겠습니다."}})
    assert sent.status_code == 200, sent.text
    append_parent_message(db_client, rid, "[TEST] 준비물은요?")

    run_all(seeded_db, rid, FollowupProposal("[TEST] 준비물은요?"))

    current = active_cards(seeded_db, rid)
    assert len(current) == 1 and current[0]["kind"] == "reply_draft"
    assert current[0]["assignee_id"] == seed.TEACHER
    assert fee_notice_count(seeded_db, rid) == 1


def test_teacher_reason_refund_still_goes_to_director(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 선생님 태도가 속상해서 환불해 주세요.")
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))
    run_all(seeded_db, rid, RefundProposal(topic_key="teacher"))
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "reply_draft" and card["assignee_id"] == seed.DIRECTOR and not card["draft"].get("text")


def test_urgent_refund_stays_urgent_without_fee_notice(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 아이가 다쳤고 환불도 해 주세요.")
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))
    run_all(seeded_db, rid, RefundProposal(urgency="urgent", risk_level="urgent", risk_category="child_safety"))
    cards = cards_of(seeded_db, rid)
    assert len(cards) == 1 and cards[0]["kind"] == "director_report"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='agent'"),
                           dict(rid=rid)) == 0


def test_no_active_director_leaves_fee_reply_unassigned_without_notice(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비를 환불해 주세요.")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.DIRECTOR))
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NULL"), dict(rid=rid))
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "")
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))
    entry.run_dispatch(root)
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "reply_draft" and card["assignee_id"] is None
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='agent'"),
                           dict(rid=rid)) == 0


def test_uncertain_fee_reply_can_be_reclassified_and_sent(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 이 환불 요청을 어떻게 봐야 할지 모르겠어요.")
    run_all(seeded_db, rid, RefundProposal(risk_level="uncertain"))
    card, = cards_of(seeded_db, rid)
    assert card["assignee_id"] == seed.DIRECTOR and card["draft"]["text"] == ""
    changed = db_client.post(f"/api/v1/cards/{card['id']}/reclassify", headers=auth(seed.DIRECTOR),
                             json={"version": 1, "risk_level": "normal", "reason": "[TEST] 원비 문의로 확인"})
    assert changed.status_code == 200, changed.text
    sent = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.DIRECTOR),
                          json={"version": 2, "decision": "edit_approve", "edited_content": {"text": "[TEST] 원장 답변"}})
    assert sent.status_code == 200, sent.text
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:rid"), dict(rid=rid)) == "sent_or_booked"


def test_director_sends_fee_reply_teacher_and_unassigned_complaint_permissions_hold(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비를 환불해 주세요.")
    run_all(seeded_db, rid, RefundProposal())
    card, = cards_of(seeded_db, rid)
    denied = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
                            json={"version": 1, "decision": "approve"})
    assert denied.status_code == 403
    sent = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.DIRECTOR),
                          json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 원장 답변"}})
    assert sent.status_code == 200, sent.text
    with seeded_db.connect() as conn:
        message = conn.scalar(text("SELECT body FROM request_messages WHERE request_id=:rid AND body=:body"),
                              dict(rid=rid, body="[TEST] 원장 답변"))
        assert message == "[TEST] 원장 답변"

    from tests.integration.db.test_a_decisions import prepare
    _, (teacher_complaint_card,), _ = prepare(seeded_db, kind="complaint")
    denied_teacher_card = db_client.post(
        f"/api/v1/cards/{teacher_complaint_card}/decisions", headers=auth(seed.DIRECTOR),
        json={"version": 1, "decision": "approve"})
    assert denied_teacher_card.status_code == 403


def test_reassigned_fee_complaint_can_be_sent_by_teacher_not_director(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비를 환불해 주세요.", kind="complaint")
    run_all(seeded_db, rid, RefundProposal())
    card, = cards_of(seeded_db, rid)

    reassigned = db_client.post(f"/api/v1/cards/{card['id']}/reassign", headers=auth(seed.DIRECTOR),
                                json={"assignee_id": str(seed.TEACHER), "reason": "[TEST] 담임에게 인계"})
    assert reassigned.status_code == 200, reassigned.text
    sent = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
                          json={"version": 2, "decision": "edit_approve",
                                "edited_content": {"text": "[TEST] 담임 확인 답변"}})
    assert sent.status_code == 200, sent.text
    denied = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.DIRECTOR),
                            json={"version": 3, "decision": "edit_approve",
                                  "edited_content": {"text": "[TEST] 원장 재답변"}})
    assert denied.status_code == 403


def test_third_fee_complaint_keeps_repeat_reason_and_can_be_sent(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    cards_seen = []
    for _ in range(3):
        rid, _ = queued("[TEST] 원비 환불이 필요해요.", kind="complaint")
        run_all(seeded_db, rid, RefundProposal(topic_key="fee"))
        cards_seen.append((rid, cards_of(seeded_db, rid)[0]))
    rid, card = cards_seen[-1]
    assert card["assignee_id"] == seed.DIRECTOR
    assert "최근 30일에 같은 주제 민원이 세 번 이상 들어왔어요" in card["draft"]["reason"]
    sent = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=auth(seed.DIRECTOR),
                          json={"version": 1, "decision": "edit_approve",
                                "edited_content": {"text": "[TEST] 원장 답변"}})
    assert sent.status_code == 200, sent.text
    with seeded_db.connect() as conn:
        assigned = conn.scalar(text("""SELECT detail->'flags'->>'repeat' FROM events
            WHERE request_id=:rid AND action='assigned' AND detail->>'dispatch_id'=(
              SELECT id::text FROM agent_dispatch WHERE incident_id=:rid AND seq=1)"""), dict(rid=rid))
    assert assigned == "true"


def test_fee_reason_consultation_keeps_real_slots_and_teacher_can_confirm(db_client, seeded_db, monkeypatch):
    rid = run_fee_consultation(seeded_db, monkeypatch)
    with seeded_db.connect() as conn:
        consult_card = conn.scalar(text("SELECT id FROM cards WHERE request_id=:rid AND kind='consult_slots'"),
                                   dict(rid=rid))
        reports = conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid AND kind='director_report'"),
                              dict(rid=rid))
        notices = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid AND detail->>'scope_notice_kind'='fee'"),
                              dict(rid=rid))
        status = conn.scalar(text("SELECT status FROM requests WHERE id=:rid"), dict(rid=rid))
        slot_id = conn.scalar(text("SELECT id FROM consultation_slots WHERE card_id=:card ORDER BY rank LIMIT 1"),
                              dict(card=consult_card))
    assert consult_card and reports == notices == 1 and status == "needs_info" and slot_id
    choice = db_client.post(f"/api/v1/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                            json={"slot_ids": [slot_id]})
    assert choice.status_code == 200, choice.text
    booking = db_client.post(f"/api/v1/cards/{consult_card}/bookings", headers=auth(seed.TEACHER),
                             json={"version": 1, "slot_id": slot_id})
    assert booking.status_code == 200, booking.text
    assert booking.json()["request"]["status"] == "sent_or_booked"


def test_fee_report_save_failure_rolls_back_notice(seeded_db, monkeypatch):
    rid = run_fee_consultation(seeded_db, monkeypatch, fail_report=True)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid AND detail->>'scope_notice_kind'='fee'"),
                           dict(rid=rid)) == 0
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid AND kind='director_report'"),
                           dict(rid=rid)) == 0


@pytest.mark.parametrize("handoff", [False, True], ids=["no_model", "handoff"])
def test_refund_no_model_and_handoff_keep_director_flags_and_notice(seeded_db, monkeypatch, handoff):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 때문에 환불해 주세요.")
    with seeded_db.connect() as conn:
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NULL"), dict(rid=rid))
    monkeypatch.setattr(entry, "run_worker", lambda *_: (_ for _ in ()).throw(AssertionError("answer AI ran")))

    if handoff:
        entry.run_dispatch(root, handoff=True)
    else:
        entry.run_dispatch(root)

    cards = cards_of(seeded_db, rid)
    assert len(cards) == 1 and cards[0]["kind"] == "reply_draft"
    assert cards[0]["assignee_id"] == seed.DIRECTOR and cards[0]["draft"]["text"] == ""
    with seeded_db.connect() as conn:
        flags = conn.execute(text("""
            SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
              AND detail->>'dispatch_id'=(SELECT id::text FROM agent_dispatch WHERE incident_id=:rid AND seq=1)
        """), dict(rid=rid)).scalar_one()
        assert flags["by_hand"] == "fee"
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='agent'"),
                           dict(rid=rid)) == 1
        assert conn.scalar(text("""SELECT count(*) FROM notifications WHERE request_id=:rid AND recipient_id=:director
                                 AND kind='new_card'"""), dict(rid=rid, director=seed.DIRECTOR)) == 1


class UrgentFeeSplitProposal:
    def json(self, system, user):
        body = "[TEST] 원비 환불해 주세요. 아이가 계속 토해요."
        return {
            "topic_key": "fee", "out_of_scope_kind": "payment", "urgency": "normal",
            "items": [
                {"work_type": "inquiry", "quote": "[TEST] 원비 환불해 주세요.", "topic_key": "fee",
                 "out_of_scope_kind": "payment", "urgency": "normal"},
                {"work_type": "inquiry", "quote": "아이가 계속 토해요.", "risk_level": "urgent",
                 "risk_category": "child_safety", "urgency": "urgent"},
            ],
        }


def test_urgent_item_overrides_mixed_fee_and_creates_only_urgent_report(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 환불해 주세요. 아이가 계속 토해요.")
    run_all(seeded_db, rid, UrgentFeeSplitProposal())

    cards = cards_of(seeded_db, rid)
    assert [(card["kind"], card["assignee_id"]) for card in cards] == [("director_report", seed.DIRECTOR)]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid AND detail->>'scope_notice_kind'='fee'"),
                           dict(rid=rid)) == 0
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='agent'"),
                           dict(rid=rid)) == 0
