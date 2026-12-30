"""[TEST] 보호자 문의에서 접수일과 처리 상태를 실제 돌봄 근거로 확인한다."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.api.schemas.requests import CareDecisionIn
from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.documents import answer
from app.modules.requests import care, commands
from tests.integration.db.test_a_dispatch_store import ORG
from tests.integration.db.test_a_reply import model, run, start
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_care_read import Reader

TODAY = datetime.now(KST).date()
DAY = TODAY - timedelta(days=6)
QUESTION = f"[TEST] {DAY} 제가 남긴 귀가 신청 시각과 처리 상태가 궁금해요."
BODY = "오후 두 시에 데리러 갈게요."


def intake(conn, *, kind="pickup", day=DAY, parent=seed.PARENT, child=seed.CHILD, body=BODY, design="a"):
    req, _ = commands.intake(conn, users.get_user(parent), type=kind, child_id=child, body="[TEST] " + body,
                             design=design, client_request_id=str(uuid4()), trace_id="[TEST]")
    if day != TODAY:
        conn.execute(text("UPDATE requests SET created_at=:at,care_date=CASE WHEN care_date IS NULL THEN NULL ELSE ((:at) AT TIME ZONE 'Asia/Seoul')::date END WHERE id=:id"),
                     dict(at=datetime.combine(day, datetime.min.time(), KST), id=req["id"]))
    return req["id"]


def lookup(quote=QUESTION, name="care", **args):
    return {"tool": name, "quote": quote, "args": args or {"date": str(DAY)}}


def source_rows(data):
    return [c for c in data["chunks"] if c.get("source") == "care_request"]


def stored(conn, rid):
    row, = conn.execute(text("SELECT id FROM cards WHERE request_id=:id"), dict(id=rid))
    card = cards.get_card(conn, ORG, row.id)
    assert card["kind"] == "reply_draft" and card["status"] == "pending"
    assert len(commands.messages(conn, ORG, rid)) == 1
    return card


@pytest.mark.parametrize("state,label", [
    ("received", "아직 선생님 확인 전이에요"), ("assigned", "아직 인계 완료 표시 전이에요"),
    ("completed", "인계 완료로 표시돼 있어요"), ("cancelled", "취소하신 상태예요"),
    ("rejected", "처리할 수 없다고 답한 상태예요"),
])
def test_only_this_guardians_request_on_the_asked_day(seeded_db, monkeypatch, state, label):
    with seeded_db.begin() as conn:
        target = intake(conn)
        intake(conn, day=TODAY, body="오늘 늦게")
        conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:o,:c,:p,'other')"),
                     dict(o=ORG, c=seed.CHILD, p=seed.PARENT_OTHER))
        intake(conn, parent=seed.PARENT_OTHER, body="다른 보호자")
        intake(conn, parent=seed.PARENT_OTHER, child=seed.CHILD_OTHER, body="다른 반")
        rid = start(conn, body=QUESTION)
    if state == "cancelled":
        care.cancel(users.get_user(seed.PARENT), target)
    elif state == "rejected":
        care.decision(users.get_user(seed.TEACHER), target, CareDecisionIn(decision="reject", version=1, reason_text="불가"))
    elif state != "received":
        care.decision(users.get_user(seed.TEACHER), target, CareDecisionIn(decision="confirm", version=1, pickup_check="guardian_call"))
        if state == "completed":
            care.decision(users.get_user(seed.TEACHER), target, CareDecisionIn(decision="complete", version=1, pickup_check="guardian_call"))
    model(monkeypatch, lambda data: pytest.fail("작성 AI를 부르지 않는다"))
    result, = run(seeded_db, rid, Reader({"care_sources": [lookup()]}))
    assert not result.holds and not result.reports
    with seeded_db.connect() as conn:
        draft = stored(conn, rid)["draft"]
        evidence, = draft["care_evidence"]
        assert (evidence["request_id"], evidence["request_date"], evidence["quote"]) == (str(target), str(DAY), "[TEST] " + BODY)
        assert draft["text"].startswith(f"{DAY.month}월 {DAY.day}일에 접수된 귀가 요청은 ") and label in draft["text"]
        assert draft["text"].count("\n") == 0
        assert commands.get_request(conn, ORG, target)["status"] == ("rejected" if state == "cancelled" else state)


def test_mixed_sources_keep_record_document_and_medication(seeded_db, monkeypatch):
    record_question = f"{DAY}에 어떤 놀이를 했는지"
    care_question = "오늘 약 부탁도 접수됐는지"
    question = f"[TEST] {record_question}, {care_question}, {EVENT} 준비물도 알려 주세요."
    upload(f"{EVENT} 준비물은 물통")
    with seeded_db.begin() as conn:
        target = intake(conn, kind="medication", day=TODAY, body="간식 뒤 약 부탁드려요. 010-1234-5678")
        record = conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body)
            VALUES (:o,:r,:c,:d,:t,'[TEST] 블록 쌓기') RETURNING id
        """), dict(o=ORG, r=seed.CLASS_STAR, c=seed.CHILD, d=DAY, t=seed.TEACHER))
        rid = start(conn, body=question)
    calls = [lookup(record_question, "child_records"), lookup(care_question, date=str(TODAY)),
             lookup(EVENT, "documents", doc_type="notice", query=EVENT)]
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        doc = next((c for c in seen if "준비물은 물통" in c["content"]), None)
        if not doc:
            return dict(text="", evidence=[], no_evidence=True)
        return dict(text="블록 쌓기를 했어요. 물통을 챙겨 주세요.", evidence=[
            dict(chunk_id=doc["chunk_id"], quote="준비물은 물통"),
            dict(chunk_id=None, source="daily_record", record_id=str(record), quote="블록 쌓기"),
        ])

    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": calls}))
    assert not source_rows(dict(chunks=seen)) and "간식 뒤 약" not in str(seen)
    assert not result.holds
    with seeded_db.connect() as conn:
        card = stored(conn, rid)
        assert card["draft"]["care_evidence"][0]["request_id"] == str(target)
        assert card["draft"]["record_evidence"][0]["record_id"] == str(record)
        assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == "준비물은 물통"


@pytest.mark.parametrize("outcome", ["empty", "timeout", "wrong_id", "invalid_date", "unquoted", "complaint", "outside"])
def test_lookup_failure_absence_and_denied_queries(seeded_db, monkeypatch, outcome):
    with seeded_db.begin() as conn:
        rid = start(conn, "complaint" if outcome == "complaint" else "inquiry", QUESTION)
    attempts, children = [], set()

    def read(conn, org, scope, day):
        attempts.append(day)
        children.add(scope.child_id)
        if outcome == "timeout":
            raise TimeoutError("[TEST]")
        return []

    monkeypatch.setattr(commands, "care", read)
    model(monkeypatch, lambda data: dict(text="", evidence=[], no_evidence=True))
    invalid = {"wrong_id": lookup(date=str(DAY), child_id=str(seed.CHILD_OTHER)),
               "invalid_date": lookup(date=str(TODAY - timedelta(days=367))), "unquoted": lookup("없는 문장")}
    plan = {"care_sources": [invalid.get(outcome, lookup())]}
    if outcome == "outside":
        plan["out_of_scope_kind"] = "other_family"
    result, = run(seeded_db, rid, Reader(plan))
    assert attempts == {"empty": [DAY], "wrong_id": [DAY], "timeout": [DAY, DAY]}.get(outcome, [])
    assert children <= {seed.CHILD}  # AI가 다른 아이 번호를 붙여도 물은 아이 것만 읽는다
    expected = {"timeout": "H2", "outside": "H7"}.get(outcome, "H3")
    assert [h.code for h in result.holds] == [expected]
    if outcome in ("outside", "timeout"):
        assert not result.cards
    else:
        assert not result.cards[0].payload["evidence"]


def test_legacy_inquiry_still_reads_existing_guardian_records(seeded_db):
    with seeded_db.begin() as conn:
        target = intake(conn, design="legacy")
        rid = intake(conn, kind="inquiry", day=TODAY, body=QUESTION, design="legacy")
        req = commands.get_request(conn, ORG, rid)
    row, = answer.care_request_chunks(req, DAY)
    assert row["request_id"] == str(target) and row["request_date"] == str(DAY)
    assert row["content"] == f"[TEST] {BODY} (처리: 선생님 확인 대기)"
