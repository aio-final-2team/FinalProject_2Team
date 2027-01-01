"""[TEST] 한 보호자 글에서 나온 업무별 검토와 재전달. 모델과 시간표만 대역을 쓴다."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Barrier
from typing import get_args
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import llm
from app.api.schemas.actions import InboxFilter
from app.api.schemas.agent_reviews import ReviewDecision
from app.api.schemas.staff_instructions import StaffInstruction
from app.core import config, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import ports as schedule
from app.modules.documents import reply_service
from app.modules.orchestration import entry, review_actions, staff_instructions
from app.modules.requests import commands, requests, runner
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_care_read import answered
from tests.integration.db.test_cards import BASE, auth

X14 = [
    ("complaint", "메아리서랍에 남긴 가족 녹음을 집에서도 들을 수 있는 줄 알았는데 이용 안내가 불친절하네요. 파일을 내려받아도 되는지 알려 주세요."),
    ("consultation", "이용 문제로 오늘 오후 3시에 면담을 신청합니다. 이미 찼으면 같은 날 남는 때를 알려주세요."),
]
X15 = [
    ("pickup", "오늘 유나 하원은 제가 저녁 6시에 직접 갈게요."),
    ("inquiry", "이번 재원 신청 마감이 언제인지, 종이로도 낼 수 있는지 궁금합니다."),
    ("consultation", "진급 문제로 오늘 오후에 담임 면담도 신청할게요."),
]
TODAY = datetime.now(KST).date()
SUNDAY = TODAY + timedelta(days=7 - TODAY.isoweekday() % 7)  # 해가 바뀌면 요일이 달라져 날짜를 박아 두지 않아요
M23 = [
    ("complaint", "물결판화 작품은 가져왔는데 설명을 못 들어서 답답해요. 어디서 말려야 하나요?"),
    ("consultation", f"이 문제로 담임 면담도 신청합니다. 제가 쉬는 {SUNDAY.month}월 {SUNDAY.day}일 일요일에만 가능한데 만날 수 있을까요?"),
]


def items(parts):
    return [dict(work_type=job, quote=quote) for job, quote in parts]


@pytest.fixture
def scenario(seeded_db, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    room = uuid4()
    # 후보 날짜 필터는 요청한 날(오늘)과 같은 날의 후보만 남기므로 시험 후보도 오늘 날짜로 둔다.
    start = datetime.now(KST).replace(hour=15, minute=30, second=0, microsecond=0)
    slots = [dict(room="상담실", room_id=room, start=start + timedelta(minutes=30*i)) for i in range(3)]
    monkeypatch.setattr(requests, "_slot_candidates", lambda *args: slots)
    monkeypatch.setattr(schedule, "consult_slots", lambda *args, **kwargs: slots)
    monkeypatch.setattr(schedule, "available", lambda *args, **kwargs: slots)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(entry, "run_care_soon", lambda _: None)
    calls, questions, plan = [], [], {}
    quote = "메아리서랍 파일은 내려받을 수 없습니다. 재원 신청은 12월 11일까지 종이 신청서도 가능합니다."
    upload(quote)

    def model(self, system, user):
        data = json.loads(user)
        if self.role == "SUPERVISOR":
            if "request_type" in data:
                calls.append(data)
                return answered(plan)
            return {}
        if self.role == "DOCUMENT":
            questions.append(data["question"])
            source = next(c for c in data["chunks"] if quote in c["content"])
            return dict(text=quote, evidence=[dict(chunk_id=source["chunk_id"], quote=quote)])
        return dict(passed=True, issues=[])

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    parent = users.get_user(seed.PARENT)

    def create(parts, *, proposal=None, concurrent=False, design="a", **fields):
        key = str(uuid4())
        plan.update(items=items(parts) if proposal is None else proposal, **fields)
        body = " ".join(part for _, part in parts)
        barrier = Barrier(2) if concurrent else None

        def intake(_):
            if barrier:
                barrier.wait(timeout=30)
            with seeded_db.begin() as conn:
                req, created = commands.intake(conn, parent, type=parts[0][0], child_id=seed.CHILD, body=body,
                                               client_request_id=key, trace_id="[TEST]", design=design)
                return req["id"], created

        if concurrent:
            with ThreadPoolExecutor(2) as pool:
                rows = list(pool.map(intake, range(2)))
                rid, = {key for key, _ in rows}
                assert sorted(created for _, created in rows) == [False, True]
                list(pool.map(runner.run_request, [rid, rid]))
            barrier = None
            assert intake(None) == (rid, False)
        else:
            rid, created = intake(None)
            assert created
        if design == "legacy":
            monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
        runner.run_request(rid)
        return rid

    create.plan = plan
    return create, calls, questions, slots


def results(engine, rid, *, notices=0, handoffs=()):
    with engine.connect() as conn:
        messages = commands.messages(conn, seed.ORG, rid)
        # 권한 밖 안내는 보호자 글 하나에 같은 종류를 한 번만 남긴다.
        assert [m["sender_type"] for m in messages] == ["user", *["agent"] * notices]
        assert conn.scalars(text("SELECT detail->>'handoff_reason' FROM events WHERE request_id=:id AND detail ? 'handoff_reason'"),
                            dict(id=rid)).all() == list(handoffs)
        return conn.execute(text("""
            SELECT d.work_type,d.status,d.evidence_start,d.evidence_end,r.kind,r.payload,r.card_id,h.code
            FROM agent_dispatch d LEFT JOIN agent_reviews r ON r.dispatch_id=d.id
              LEFT JOIN agent_holds h ON h.dispatch_id=d.id AND h.released_at IS NULL
            WHERE d.incident_id=:id AND d.seq IS NOT NULL ORDER BY d.seq
        """), dict(id=rid)).all()


def test_x14_concurrent_complaint_and_consultation(seeded_db, db_client, scenario):
    create, calls, questions, slots = scenario
    parent = users.get_user(seed.PARENT)
    before = requests.listing(parent, None, 1, 100, "-updated_at")["total"]
    for slot, minutes in zip(slots, (60, 30, 30), strict=True):
        slot["start"] -= timedelta(minutes=minutes)
    rid = create(X14, concurrent=True)
    rows = results(seeded_db, rid)
    assert [r.work_type for r in rows] == ["complaint", "consultation"]
    reply, consult = rows
    assert [(r.kind, r.status, r.code) for r in rows] == [
        ("reply_draft", "done", None), ("consult_slots", "done", None)]
    assert len(calls) == 1 and questions == [X14[0][1]]
    assert reply.card_id and not consult.card_id
    assert consult.payload["evidence_ids"] == [str(s["room_id"]) for s in slots]
    assert all(f"{s['start']:%H:%M}" in consult.payload["text"] for s in slots)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:id"), dict(id=reply.card_id)) == 1
    listing = requests.listing(parent, None, 1, 100, "-updated_at")
    assert listing["total"] == before + 1
    assert [r["type"] for r in listing["items"] if r["id"] == rid] == ["complaint"]
    teacher = auth(seed.TEACHER)
    approved = db_client.post(f"{BASE}/cards/{reply.card_id}/decisions", headers=teacher,
                              json=dict(version=1, decision="approve"))
    assert approved.status_code == 200, approved.text
    assert approved.json()["request"]["status"] == "sent_or_booked"
    pending = db_client.get(BASE + "/staff/reviews", headers=teacher).json()["items"]
    assert [r["kind"] for r in pending if r["target"]["source_id"] == str(rid)] == ["consult_slots"]


def split_requests(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT r.id,r.type,r.body FROM events e JOIN requests r
              ON r.id=(e.detail->>'care_split_request_id')::uuid
            JOIN agent_dispatch d ON d.id::text=e.detail->>'dispatch_id'
            WHERE e.request_id=:id AND e.detail ? 'care_split_request_id' GROUP BY r.id ORDER BY min(d.seq)
        """), dict(id=rid)).all()


def run_splits(engine, rid, create):
    linked = split_requests(engine, rid)
    for req in linked:
        if req.type != "inquiry":
            continue  # 상담은 자체 실행 큐에 남겨 두고 이 시험에서는 문의 답장만 실행해요.
        create.plan.clear()
        create.plan.update(items=items([(req.type, req.body)]))
        runner.run_request(req.id)
    return linked


def test_x15_pickup_and_two_independent_requests(seeded_db, scenario):
    create, _, questions, _ = scenario
    proposal = items(X15)
    proposal[0].update(pickup_relation="직접", pickup_time="저녁 6시")
    rid = create(X15, proposal=proposal)
    rows = results(seeded_db, rid)
    assert [r.kind for r in rows] == ["needs_info", None, None]
    assert all(r.status == "done" and not r.card_id and not r.code for r in rows)
    assert all(word in rows[0].payload["text"] for word in ("직접", "저녁 6시", "확인"))
    assert rows[0].payload["evidence_ids"] == [str(rid)]
    body = " ".join(s for _, s in X15)
    assert [(r.work_type, body[r.evidence_start:r.evidence_end]) for r in rows] == X15
    linked = run_splits(seeded_db, rid, create)
    assert [(r.type, r.body) for r in linked] == X15[1:]
    assert questions == [X15[1][1]]
    assert results(seeded_db, linked[0].id)[0].card_id
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, linked[1].id)["status"] == "received"
    runner.run_request(rid)
    assert split_requests(seeded_db, rid) == linked and results(seeded_db, rid) == rows


@pytest.mark.parametrize("order", ["teacher_first", "director_first"])
def test_refund_and_preparation_questions_keep_separate_cards_in_either_order(db_client, seeded_db, scenario, order):
    create, _, questions, _ = scenario
    parts = [("inquiry", X14[0][1]), ("inquiry", "원비 납부일 알려 주세요.")]
    proposal = [dict(work_type="inquiry", quote=parts[0][1], topic_key="belongings"),
                dict(work_type="inquiry", quote=parts[1][1], topic_key="fee", out_of_scope_kind="payment")]
    rid = create(parts, proposal=proposal)
    rows = results(seeded_db, rid, notices=1)
    assert [row.kind for row in rows] == ["reply_draft", "reply_draft"]
    cards = [row for row in rows if row.card_id]
    assert len(cards) == 2 and questions == [parts[0][1]]
    teacher_card, director_card = cards
    with seeded_db.connect() as conn:
        assigned = conn.execute(text("""SELECT d.work_type,e.detail->'flags' FROM agent_dispatch d
            JOIN events e ON e.request_id=d.incident_id AND e.action='assigned'
              AND e.detail->>'dispatch_id'=d.id::text WHERE d.incident_id=:rid AND d.seq IS NOT NULL ORDER BY d.seq"""),
                                dict(rid=rid)).all()
        assert assigned[0][1].get("by_hand") is None
        assert assigned[1][1]["by_hand"] == "fee"
    first, second = ((teacher_card, seed.TEACHER), (director_card, seed.DIRECTOR)) if order == "teacher_first" else (
        (director_card, seed.DIRECTOR), (teacher_card, seed.TEACHER))
    for row, actor in (first, second):
        payload = ({"version": 1, "decision": "approve"} if actor == seed.TEACHER else
                   {"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 원장 답변"}})
        response = db_client.post(f"/api/v1/cards/{row.card_id}/decisions", headers=auth(actor),
                                  json=payload)
        assert response.status_code == 200, response.text
        other = second[0] if row.card_id == first[0].card_id else first[0]
        other_actor = second[1] if row.card_id == first[0].card_id else first[1]
        assert db_client.get(f"/api/v1/cards/{other.card_id}", headers=auth(other_actor)).status_code == 200
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:rid"), dict(rid=rid)) == "sent_or_booked"
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='user' AND sender_id<>:parent"),
                           dict(rid=rid, parent=seed.PARENT)) == 2


def test_whole_payment_does_not_swallow_medication_item(seeded_db, scenario):
    create, _, _, _ = scenario
    parts = [("complaint", "원비 환불해 주세요."), ("medication", "오늘 약 먹여 주세요.")]
    proposal = [dict(work_type="complaint", quote=parts[0][1], topic_key="other"),
                dict(work_type="medication", quote=parts[1][1], topic_key="health")]
    rid = create(parts, proposal=proposal, out_of_scope_kind="payment")
    rows = results(seeded_db, rid, notices=1)
    assert [row.work_type for row in rows] == ["complaint", "medication"]
    assert rows[0].kind == "reply_draft" and rows[0].payload["text"] == ""
    assert rows[1].kind == "needs_info" and "오늘 케어" in rows[1].payload["text"]


@pytest.mark.parametrize("followup,fee", [("원비 환불은 어떻게 되나요?", True), ("김장 체험 준비물은 무엇인가요?", False)],
                         ids=["fee_followup", "preparation_followup"])
def test_fee_and_preparation_followups_route_independently_and_notice_once(seeded_db, scenario, followup, fee):
    create, _, _, _ = scenario
    initial = [("inquiry", "이번 주 일정 알려 주세요?")]
    rid = create(initial)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, f"[TEST] {followup}")
    runner.run_request(rid)
    with seeded_db.connect() as conn:
        notices = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid AND detail->>'scope_notice_kind'='fee'"),
                              dict(rid=rid))
        fee_items = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:rid AND action='assigned' AND detail->'flags'->>'by_hand'='fee'"),
                                dict(rid=rid))
        cards = conn.execute(text("""SELECT c.kind,c.assignee_id FROM cards c WHERE c.request_id=:rid"""),
                             dict(rid=rid)).all()
    assert notices == int(fee) and fee_items == int(fee)
    assert any(card.kind == "reply_draft" and card.assignee_id == (seed.DIRECTOR if fee else seed.TEACHER)
               for card in cards)


def test_m23_tool_failure_keeps_schedule(seeded_db, monkeypatch, scenario):
    create, _, _, slots = scenario
    slots.clear()

    def failed(*args):
        raise RuntimeError("[TEST] draft_answer")

    monkeypatch.setattr(reply_service, "draft_answer", failed)
    rid = create(M23)
    rows = results(seeded_db, rid, handoffs=["ai_failed"])
    assert [(r.status, r.kind, r.code) for r in rows] == [("failed", "reply_draft", None), ("done", "needs_info", None)]
    assert rows[1].kind == "needs_info" and "다른" in rows[1].payload["text"]


def test_legacy_keeps_one_complaint_after_switch(seeded_db, scenario, monkeypatch):
    create, calls, questions, _ = scenario
    monkeypatch.setattr("app.modules.requests.agent_stub.prefetch_public", lambda *a, **kw: {})
    rid = create(X14, design="legacy")
    assert not results(seeded_db, rid) and not questions
    assert len(calls) == 1 and calls[0]["request_type"] == "complaint"
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        assert (req["type"], req["status"]) == ("complaint", "awaiting_review")
        card, = conn.execute(text("SELECT kind,status,draft,check_result FROM cards WHERE request_id=:id"), dict(id=rid))
        assert (card.kind, card.status) == ("reply_draft", "pending")
        assert not card.draft.get("text")
        assert card.check_result["passed"] is False and card.check_result["attempt"] == 0


def test_invalid_span_or_job_cannot_add_work(seeded_db, scenario):
    create, _, _, _ = scenario
    for extra in [dict(work_type="consultation", quote="없는 글"), dict(work_type="photo", quote=X14[1][1])]:
        rid = create(X14, proposal=[items(X14)[0], extra])
        row, = results(seeded_db, rid)
        assert row.work_type == "complaint" and row.evidence_start == 0


def test_urgent_secondary_blocks_all_workers(seeded_db, scenario):
    create, _, questions, _ = scenario
    proposal = items(X15)
    proposal[-1]["risk_level"] = "urgent"
    rows = results(seeded_db, create(X15, proposal=proposal))
    assert [(r.work_type, r.status, r.kind) for r in rows] == [
        ("pickup", "escalated", "director_report"), ("inquiry", "done", None),
        ("consultation", "done", None)]
    assert (rows[0].evidence_start, rows[0].evidence_end) == (0, len(" ".join(s for _, s in X15)))
    assert not questions


def test_urgent_complaint_reports_first_and_keeps_consultation(seeded_db, scenario):
    create, calls, questions, _ = scenario
    parts = [("complaint", "[TEST] 어제 친구가 밀어서 무릎을 다쳤는데 연락이 없었어요."), X14[1]]
    rid = create(parts)
    report, consult = results(seeded_db, rid)
    assert (report.work_type, report.status, report.kind) == ("complaint", "escalated", "director_report")
    assert (consult.work_type, consult.status, consult.kind, consult.code) == (
        "consultation", "done", "needs_info", None)
    assert report.card_id and not consult.card_id
    assert len(calls) == 1 and not questions
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "escalated"
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid)) == 1
    teacher = users.get_user(seed.TEACHER)
    row, = [r for r in review_actions.listing(teacher, None, None, 1, 100)["items"]
            if r["target"]["source_id"] == str(rid)]
    linked = review_actions.decide(teacher, row["id"], ReviewDecision(action="create_followup", version=row["version"]))
    with seeded_db.connect() as conn:
        followup = commands.get_request(conn, seed.ORG, linked.followup_request_id)
    assert (followup["type"], followup["body"]) == X14[1]


def test_scope_hold_is_per_item(seeded_db, scenario):
    create, _, questions, _ = scenario
    parts = [("inquiry", "다른 집 아이의 신청서를 보내 주세요."), X14[1]]
    proposal = items(parts)
    proposal[0]["out_of_scope_kind"] = "other_family"
    rid = create(parts, proposal=proposal)
    rows = results(seeded_db, rid, notices=1)
    assert [(r.work_type, r.code, r.kind) for r in rows] == [
        ("inquiry", "H7", "director_report"), ("consultation", None, "consult_slots")]
    assert not questions


def test_secondary_care_becomes_its_own_care_request(seeded_db, scenario):
    """문의에 함께 적은 귀가는 그 아이의 케어 요청(확인 전)이 된다. AI가 적은 다른 아이 ID는 쓰지 않는다(12/24 T3)."""
    create, _, _, _ = scenario
    parts = [X15[1], X15[0]]
    proposal = items(parts)
    proposal[1].update(pickup_relation="할머니", pickup_time="저녁 6시", child_id=str(seed.CHILD_OTHER))
    rid = create(parts, proposal=proposal)
    reply, care = results(seeded_db, rid)
    assert reply.card_id and care.kind == "needs_info" and care.card_id is None
    assert "할머니" not in care.payload["text"] and "오늘 케어" in care.payload["text"]
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        assert (req["type"], req["child_id"], req["care_detail"]) == ("inquiry", seed.CHILD, {})
        split = conn.execute(text("SELECT * FROM requests WHERE type='pickup' AND body=:body"),
                             dict(body=X15[0][1])).mappings().all()
        assert [(r["child_id"], r["status"]) for r in split] == [(seed.CHILD, "received")]


def test_staff_inquiry_with_schedule_keeps_other_job_on_failure(seeded_db, scenario, monkeypatch):
    teacher = users.get_user(seed.TEACHER)
    data = StaffInstruction(classroom_id=seed.CLASS_STAR, child_id=seed.CHILD, work_type="inquiry",
                            body="[TEST] 재원 안내와 상담 가능한 시간도 찾아주세요.")

    def model(self, system, user):
        return dict(jobs=["inquiry", "consultation", "inquiry"])

    def failed(*args):
        raise RuntimeError("[TEST] draft_answer")

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    monkeypatch.setattr(staff_instructions, "_reply", failed)
    key = staff_instructions.submit(teacher, data)
    assert staff_instructions.submit(teacher, data) == key
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""
            SELECT d.work_type,d.status,r.kind,r.card_id,h.code FROM agent_dispatch d
            JOIN agent_reviews r ON r.dispatch_id=d.id LEFT JOIN agent_holds h ON h.dispatch_id=d.id
            WHERE d.incident_id=:id ORDER BY d.seq
        """), dict(id=key)).all()
        assert rows == [("inquiry", "held", "director_report", None, "H2"),
                        ("consultation", "done", "consult_slots", None, None)]


def test_secondary_reply_without_evidence_keeps_siblings(seeded_db, scenario, monkeypatch):
    create, _, _, _ = scenario
    monkeypatch.setattr("agents.graphs.answer.write_answer", lambda *a, **kw: dict(
        text="[TEST] 자료에서 확인하지 못했어요.", no_evidence=True, partial=False, conflict=False,
        evidence=[], check_result=dict(passed=True, issues=[], attempt=1)))
    rid = create(X15)
    linked = run_splits(seeded_db, rid, create)
    rows = results(seeded_db, rid)
    assert [(r.work_type, r.status, r.code) for r in rows] == [
        ("pickup", "done", None), ("inquiry", "done", None), ("consultation", "done", None)]
    inquiry, = results(seeded_db, linked[0].id)
    assert (inquiry.kind, inquiry.status, inquiry.code) == ("reply_draft", "held", "H3")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:id"), dict(id=inquiry.card_id)) == 0
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, linked[1].id)["status"] == "received"


@pytest.mark.parametrize("decision", ["confirm", "complete"])
def test_care_progress_keeps_separate_requests(seeded_db, scenario, decision):
    """[TEST] 케어를 확인·완료해도 별도로 접수한 문의·상담 카드는 남아요."""
    from app.api.schemas.requests import CareDecisionIn
    from app.modules.requests import care

    create, _, _, _ = scenario
    rid, teacher = create(X15), users.get_user(seed.TEACHER)
    linked = run_splits(seeded_db, rid, create)
    for action in (["confirm"] if decision == "confirm" else ["confirm", "complete"]):
        care.decision(teacher, rid, CareDecisionIn(decision=action, version=1, pickup_check="guardian_call"))
    rows = review_actions.listing(teacher, None, None, 1, 100)["items"]
    assert not [r for r in rows if r["target"]["source_id"] == str(rid)]
    with seeded_db.connect() as conn:
        cards = conn.execute(text("SELECT request_id,kind,status FROM cards WHERE request_id IN (:a,:b)"),
                             dict(a=linked[0].id, b=linked[1].id)).all()
    assert [(r.request_id, r.kind, r.status) for r in cards] == [(linked[0].id, "reply_draft", "pending")]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, linked[1].id)["status"] == "received"


@pytest.mark.parametrize("entrypoint", ["review", "command"])
def test_complaint_can_link_confirmed_consultation(seeded_db, scenario, entrypoint):
    """[충돌] 후속 접수 주인의 inquiry 한정 허용 목록을 함께 넓혀야 한다."""
    create, _, _, _ = scenario
    rid, teacher = create(X14), users.get_user(seed.TEACHER)
    if entrypoint == "review":
        rows = review_actions.listing(teacher, None, None, 1, 100)["items"]
        row, = [r for r in rows if r["target"]["source_id"] == str(rid)]
        assert "create_followup" in row["allowed_actions"]
    else:
        with seeded_db.begin() as conn:
            key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND work_type='consultation'"),
                              dict(id=rid))
            linked = commands.create_followup(conn, seed.ORG, key, confirmed_by=teacher.id)
            req = commands.get_request(conn, seed.ORG, linked)
            assert (req["type"], req["body"]) == ("consultation", X14[1][1])


def staff_rows(client, path, rid, *, key="source_id"):
    page = client.get(f"{BASE}/{path}", headers=auth(seed.TEACHER)).json()["items"]
    return [r for r in page if str(r.get("target", r).get(key)) == str(rid)]


@pytest.mark.parametrize("kind", ["inquiry", "consultation"])
def test_chosen_type_differs_from_text(seeded_db, db_client, scenario, kind):
    create, _, questions, _ = scenario
    medicine, ride = "[TEST] 점심 뒤에 콧물약 3ml 부탁드려요.", "오늘은 삼촌이 4시에 데리러 가요."
    proposal = [dict(work_type="medication", quote=medicine, medication_name="콧물약", medication_dose="3ml"),
                dict(work_type="pickup", quote=ride, pickup_relation="삼촌", pickup_time="4시")]
    rid = create([(kind, medicine), ("pickup", ride)], proposal=proposal)
    rows = results(seeded_db, rid)
    assert [(r.work_type, r.kind, r.status, bool(r.card_id)) for r in rows[:2]] == [
        ("medication", "needs_info", "done", False), ("pickup", "needs_info", "done", False)]
    assert len(rows) == 2 and not questions
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid))
    assert (req["type"], req["status"]) == (kind, "awaiting_review")
    assert {r["target"]["work_type"] for r in staff_rows(db_client, "staff/reviews", rid)} == {"medication", "pickup"}


def test_notice_without_card_stays_in_teacher_reviews(seeded_db, db_client, scenario):
    create, _, questions, _ = scenario
    body = "[TEST] 내일부터 새 물통을 보내요."
    rid = create([("inquiry", body)], proposal=[dict(work_type="inquiry", quote=body, intent="notice")], intent="notice")
    row, = results(seeded_db, rid)
    assert (row.work_type, row.status, row.kind, row.card_id) == ("inquiry", "done", "reply_draft", None)
    assert not questions
    review, = staff_rows(db_client, "staff/reviews", rid)
    assert review["request_preview"] == body and "create_followup" not in review["allowed_actions"]
    done = db_client.post(f"{BASE}/staff/reviews/{review['id']}/decisions", headers=auth(seed.TEACHER),
                          json=dict(version=review["version"], action="confirm"))
    assert done.status_code == 200, done.text
    assert not staff_rows(db_client, "staff/reviews", rid)


HURT = ("어제 친구가 밀어서 무릎을 다쳤는데 연락이 없어서 속상했어요.", "상담도 하고 싶어요.")


@pytest.fixture
def hurt(scenario):
    """실제 모델처럼 함께 적은 상담까지 긴급으로 매긴다."""
    urgent = dict(urgency="urgent", risk_level="urgent", risk_category="child_safety")
    parts = list(zip(("complaint", "consultation"), HURT))
    proposal = [dict(p, **urgent) for p in items(parts)]
    return lambda: scenario[0](parts, proposal=proposal, topic_key="peer_conflict", **urgent)


def test_consultation_in_urgent_complaint_is_on_teacher_list(db_client, hurt):
    review, = staff_rows(db_client, "staff/reviews", hurt())
    assert review["target"]["work_type"] == "consultation" and review["request_preview"] == HURT[1]
    assert "create_followup" in review["allowed_actions"]


@pytest.mark.parametrize("before", [0, 2], ids=["first", "repeated"])
def test_director_gets_one_report_for_urgent_complaint(seeded_db, db_client, hurt, before):
    for _ in range(before):
        hurt()
    rid = hurt()
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        cards = conn.execute(text("SELECT id,kind,draft FROM cards WHERE request_id=:id"), dict(id=rid)).all()
        alerts = conn.execute(text("""
            SELECT kind,recipient_id FROM notifications WHERE request_id=:id ORDER BY recipient_id
        """), dict(id=rid)).all()
    card, = cards
    # 반복 민원이 겹쳐도 긴급이라는 사실과 원문은 그 한 장에 남는다.
    assert card.kind == "director_report" and "긴급" in card.draft["summary"]
    assert ("반복 민원" in card.draft["summary"]) == bool(before)
    assert (req["status"], req["risk_level"], req["risk_category"]) == ("escalated", "urgent", "child_safety")
    assert alerts == [("urgent_complaint", seed.TEACHER), ("urgent_complaint", seed.DIRECTOR)]
    listed = db_client.get(f"{BASE}/cards?size=100", headers=auth(seed.DIRECTOR)).json()["items"]
    assert [c["id"] for c in listed if c["id"] == str(card.id)] == [str(card.id)]
    detail = db_client.get(f"{BASE}/cards/{card.id}", headers=auth(seed.DIRECTOR))
    assert detail.status_code == 200 and all(part in detail.text for part in HURT)


@pytest.mark.parametrize("kind,body", [("medication", "[TEST] 진통제 3ml 먹여 주세요. 어제 원에서 손을 다쳤어요."),
                                       ("pickup", "[TEST] 아이가 다쳐서 할머니가 지금 데리러 가요.")])
def test_urgent_care_report_opens_with_urgent_complaint(seeded_db, db_client, scenario, kind, body):
    create, _, _, _ = scenario
    urgent = dict(urgency="urgent", risk_level="urgent", risk_category="child_safety")
    care, complaint = (create([(job, part)], proposal=[dict(work_type=job, quote=part)], **urgent)
                       for job, part in ((kind, body), ("complaint", "[TEST] 아이가 다쳤어요.")))
    for user in (seed.TEACHER, seed.DIRECTOR):
        tabs = {}
        for tab in ("", *(f"&filter={f}" for f in get_args(InboxFilter))):
            page = db_client.get(f"{BASE}/cards?size=100{tab}", headers=auth(user))
            assert page.status_code == 200, page.text
            tabs[tab] = {c["request_id"]: c["request_type"] for c in page.json()["items"]}
        both = {str(care): kind, str(complaint): "complaint"}
        for tab in ("", "&filter=needs_review"):
            assert both.items() <= tabs.pop(tab).items()
        assert not any(both.keys() & rows for rows in tabs.values())


@pytest.mark.parametrize("kind,body,name", [("medication", "[TEST] 해열제 3ml 먹여 주세요. 어제 원에서 손을 다쳤어요.", "투약"),
                                            ("pickup", "[TEST] 아이가 다쳐서 이모가 지금 데리러 가요.", "귀가")])
def test_director_is_told_once_about_urgent_care(seeded_db, db_client, scenario, kind, body, name):
    create, _, _, _ = scenario

    def alerts(rid):
        with seeded_db.connect() as conn:
            return conn.execute(text("""
                SELECT kind,recipient_id,title,body,card_id,deliver_after=created_at AS now FROM notifications
                WHERE request_id=:id ORDER BY recipient_id
            """), dict(id=rid)).all()

    plain = "[TEST] 점심 뒤에 부탁드려요."
    quiet = create([(kind, plain)], proposal=[dict(work_type=kind, quote=plain)], urgency="normal")
    assert [(a.kind, a.recipient_id) for a in alerts(quiet)] == [("care_requested", seed.TEACHER)]
    rid = create([(kind, body)], proposal=[dict(work_type=kind, quote=body)], urgency="urgent", risk_level="urgent",
                 risk_category="child_safety")
    runner.run_request(rid)
    teacher, director = alerts(rid)
    assert (teacher.kind, teacher.recipient_id) == ("care_requested", seed.TEACHER)
    assert (director.kind, director.recipient_id, director.title) == ("director_report", seed.DIRECTOR, "원장 보고 카드")
    assert director.body == f"{name} 요청에 긴급한 내용이 있어요. 먼저 확인해 주세요." and body not in director.body
    for user in (seed.TEACHER, seed.DIRECTOR):
        first = db_client.get(f"{BASE}/cards?size=100", headers=auth(user)).json()["items"][0]
        assert first["id"] == str(director.card_id) and first["is_urgent"]
        detail = db_client.get(f"{BASE}/cards/{first['id']}", headers=auth(user))
        assert body in detail.json()["request"]["body"]


ASK = ("inquiry", "[TEST] 재원 신청은 종이 신청서도 가능한가요?")


def inbox(engine, client, rid):
    """담임 받은함 카드, 새 카드 알림을 받은 사람, 요청 상태"""
    with engine.connect() as conn:
        told = conn.scalars(text("SELECT recipient_id FROM notifications WHERE request_id=:id AND kind='new_card'"),
                            dict(id=rid)).all()
        status = conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid))
    return staff_rows(client, "cards?size=100", rid, key="request_id"), told, status


@pytest.fixture
def broken(monkeypatch, scenario):
    """분류 모델은 두고 답 작성 모델만 실패시킨다. fixed를 넣으면 다시 살아난다."""
    works, state = llm.OpenAIModel.json, {}

    def model(self, system, user):
        if self.role != "SUPERVISOR" and not state.get("fixed"):
            raise llm.ModelError("[TEST] 장애") from state.get("cause")
        return works(self, system, user)

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    return state


RIDE = ("pickup", "[TEST] 오늘 이모가 4시에 데리러 가요.")


@pytest.mark.parametrize("parts,cause", [
    *(pytest.param(parts, cause, id=f"{name}-{type(cause).__name__}") for name, parts in (("one", [ASK]), ("mixed", [ASK, RIDE]))
      for cause in (None, ConnectionError(), TimeoutError())),
    pytest.param([ASK, ("inquiry", "[TEST] 방학은 언제 시작하나요?")], None, id="two"),
    pytest.param([("complaint", "[TEST] 안내가 늦어서 속상했어요.")], None, id="complaint")])
def test_failed_answer_goes_to_teacher(seeded_db, db_client, scenario, broken, parts, cause):
    broken["cause"] = cause
    rid = scenario[0](parts, urgency="normal", risk_level="normal")
    runner.run_request(rid)
    (card,), told, status = inbox(seeded_db, db_client, rid)
    assert (card["kind"], told, status) == ("reply_draft", [seed.TEACHER], "awaiting_review")
    detail = db_client.get(f"{BASE}/cards/{card['id']}", headers=auth(seed.TEACHER))
    assert runner.HANDOFF_FACTS["ai_failed"] in detail.text
    with seeded_db.connect() as conn:
        assert "director_report" not in conn.scalars(text(
            "SELECT kind FROM agent_reviews WHERE incident_id=:id"), dict(id=rid)).all()


def test_failed_slot_search_goes_to_teacher(seeded_db, db_client, scenario, monkeypatch):
    def fail(*args, **kwargs):
        raise ConnectionError("[TEST] 장애")

    monkeypatch.setattr(schedule, "available", fail)
    monkeypatch.setattr(schedule, "consult_slots", fail)
    monkeypatch.setattr(requests, "_slot_candidates", fail)
    rid = scenario[0]([("consultation", "[TEST] 오늘 오후에 상담하고 싶어요.")], urgency="normal", risk_level="normal")
    (card,), told, status = inbox(seeded_db, db_client, rid)
    assert (card["kind"], told, status) == ("reply_draft", [seed.TEACHER], "awaiting_review")


def test_failed_answer_is_sent_once(seeded_db, db_client, scenario, broken):
    rid = scenario[0]([ASK, RIDE], urgency="normal", risk_level="normal")
    (card,), _, _ = inbox(seeded_db, db_client, rid)
    sent = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
        decision="edit_approve", version=card["version"], edited_content={"text": "[TEST] 종이 신청서도 가능해요."}))
    assert sent.status_code == 200, sent.text
    # 원장 화면에도 이 문의를 다시 처리할 항목이 없고, 재전달과 점검이 와도 답장·카드·알림은 그대로다.
    listed = db_client.get(f"{BASE}/staff/reviews?size=100", headers=auth(seed.DIRECTOR)).json()["items"]
    assert all(r["target"]["work_type"] == "pickup" and not r["allowed_actions"]
               for r in listed if r["target"]["source_id"] == str(rid))
    broken["fixed"] = True
    runner.run_request(rid)
    entry.sweep(datetime.now(KST) + timedelta(hours=1), "api")
    _, told, status = inbox(seeded_db, db_client, rid)
    assert (told, status) == ([seed.TEACHER], "sent_or_booked")
    with seeded_db.connect() as conn:
        assert conn.scalars(text("SELECT id::text FROM cards WHERE request_id=:id"), dict(id=rid)).all() == [card["id"]]
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id AND sender_id=:teacher"),
                           dict(id=rid, teacher=seed.TEACHER)) == 1
