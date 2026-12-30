"""[TEST] 접수·감독·답변·카드의 실제 경계를 확인한다. 외부 모델만 대역을 쓴다."""

import json
from inspect import getmembers, isfunction, signature
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import text

from agents.graphs.role_tools import Toolbox
from agents.llm import OpenAIModel
from app.core import users
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.consultations import ports as checks
from app.modules.documents import correction_jobs
from app.modules.daily_notes import ports as notes
from app.modules.documents import ports, reply_service as reply
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import CardDraft, Claim, Incident, ReplyPorts, WorkItem
from app.modules.requests import commands, events
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_schedule import STAFF
from tests.integration.db.test_a_sources import EVENT, ORG, PARENT, upload
from tests.integration.db.test_complaints import save

QUESTION = f"[TEST] {EVENT} 준비물과 출발 시각 알려 주세요."
QUOTE = "준비물은 물통"


def start(conn, kind="inquiry", body=QUESTION):
    req, _ = commands.intake(conn, users.get_user(seed.PARENT), type=kind, child_id=seed.CHILD, body=body,
                             client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    return req["id"]


def only_supervisor(fake):
    """감독만 가짜로 바꾸고 자료 찾기·답 쓰기·답 검사는 그대로 둔다."""
    return lambda role, **options: fake if role == "SUPERVISOR" else OpenAIModel(role, **options)


def run_all(engine, rid, supervisor=None):
    """복합 글은 분류 뒤 항목마다 따로 실행된다. 결과는 저장된 검토와 카드로 확인한다."""
    with engine.connect() as conn:
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None and r["status"] == "open")
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR="test", OPENAI_API_KEY="test"), \
            patch("agents.ask.OpenAIModel", side_effect=only_supervisor(supervisor)):
        entry.run_dispatch(root["id"])


def run(engine, rid, supervisor=None):
    with engine.connect() as conn:
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None and r["status"] == "open")
    # 작업자는 반환값을 버리므로 기존 시험에서 검사할 담당 결과만 받아 둔다.
    execute, save = entry._Run.execute, entry._save
    results, root_results = {}, None

    def capture(run, row):
        nonlocal root_results
        result = execute(run, row)
        if row["seq"] is None and result is not None:
            root_results = result
        return result

    def capture_save(ports, event, claim, result, inputs):
        saved = save(ports, event, claim, result, inputs)
        if result.item.seq is not None:
            results.setdefault(result.item, result)
        return saved

    with patch.object(entry, "_save", capture_save), patch.object(entry._Run, "execute", capture), patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        if supervisor:
            with patch.dict("os.environ", LLM_MODEL_SUPERVISOR="test", OPENAI_API_KEY="test"), \
                    patch("agents.ask.OpenAIModel", side_effect=only_supervisor(supervisor)):
                entry.run_dispatch(root["id"])
        else:
            entry.run_dispatch(root["id"])
    # 분리 실행은 자식마다 결과가 있고 분류 입구 자체의 반환은 None이에요.
    return tuple(results.values()) if root_results is None else root_results


def model(monkeypatch, write):
    def respond(self, system, user):
        assert not self.retry_delays
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        return write(json.loads(user))

    monkeypatch.setattr(reply._Model, "json", respond)


def test_contract():
    for name, method in getmembers(ReplyPorts, isfunction):
        if not name.startswith("_"):
            expected = signature(method)
            assert signature(getattr(reply, name)) == expected.replace(parameters=list(expected.parameters.values())[1:])


@pytest.mark.parametrize("mode", ["partial", "conflict", "missing", "misquote"])
def test_checked_draft_and_hold(seeded_db, monkeypatch, mode):
    upload(f"{EVENT} {QUOTE}")
    calls = []

    def write(data):
        assert seeded_db.pool.checkedout() == 0
        calls.append(data)
        source = next(c for c in data["chunks"] if QUOTE in c["content"])
        evidence = [dict(chunk_id=source["chunk_id"], quote="없는 구절" if mode == "misquote" else QUOTE)]
        return dict(text="", evidence=[] if mode == "missing" else evidence, no_evidence=mode != "conflict",
                    partial=mode == "partial", facts=[dict(text="물통을 준비해 주세요.", evidence=evidence)],
                    unanswered=["출발 시각"], conflict=mode == "conflict")

    model(monkeypatch, write)
    with seeded_db.begin() as conn:
        rid = start(conn)
    result, = run(seeded_db, rid)
    assert len(calls) == (3 if mode == "misquote" else 1)
    assert len(result.cards) == 1 and not result.reports
    with seeded_db.connect() as conn:
        item = next(r for r in dispatches(conn, rid) if r["seq"])
        review, = cards.reviews(conn, ORG, item["id"])
        card = cards.get_card(conn, ORG, review["card_id"])
        assert card["kind"] == "reply_draft" and card["status"] == "pending"
        assert len(commands.messages(conn, ORG, rid)) == 1
        assert card["check_result"]["passed"] == (mode == "partial")
        assert [h.code for h in result.holds] == ([] if mode == "partial" else ["H3"])
        assert item["status"] == ("done" if mode == "partial" else "held")
        if mode == "partial":
            assert "물통" in card["draft"]["text"] and "출발 시각" in card["draft"]["text"]
            assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == QUOTE
        else:
            assert not card["draft"]["text"]


def test_complaint_filters_sources_and_reports_third(seeded_db, monkeypatch):
    upload(f"{EVENT} {QUOTE}")
    upload(f"{EVENT} 일정표 표기", kind="schedule")
    upload(f"{EVENT} 식단표 표기", kind="menu")
    with seeded_db.begin() as conn:
        for _ in range(2):
            save(conn, topic="belongings")
        rid = start(conn, "complaint", f"{EVENT} 가방 분실 관련 안내")
        rows = ports.event_lines(conn, ORG, PARENT, "inquiry", EVENT)
        rows.extend(reply.documents(conn, ORG, PARENT, "inquiry", "menu", EVENT))
        event = Incident(ORG, rid, "request", rid, dispatches(conn, rid)[0]["input_version"], "complaint", PARENT, "[TEST]")
    seen = []

    def write(data):
        seen.append(data["chunks"])
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="[TEST]", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)
    for key in ("child_records", "daily_notes", "care"):
        monkeypatch.setattr(notes, key, lambda *_: pytest.fail("[TEST] 민원 개인 조회"))
    rows.extend(dict(source=k, content="금지") for k in ("daily_note", "daily_record", "care_request"))
    assert reply.draft_answer(event, WorkItem(1, "complaint"), rows).cards
    assert all("금지" not in c["content"] for c in seen[0])
    for label in ("일정표 표기", "식단표 표기"):
        assert any(label in c["content"] for c in seen[0])
    result, = run(seeded_db, rid)
    assert [r.reason for r in result.reports] == ["반복 민원"]
    with seeded_db.connect() as conn:
        assert sorted(r["kind"] for r in cards.reviews(conn, ORG, dispatches(conn, rid)[-1]["id"])) == [
            "director_report", "reply_draft"]


def test_notice_and_transport(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        notice, inquiry = start(conn), start(conn)
    calls = []

    def timeout(*args):
        calls.append(args[-2])
        raise TimeoutError

    monkeypatch.setattr(reply, "documents", timeout)
    received, = run(seeded_db, notice, SimpleNamespace(json=lambda *_: {"intent": "notice"}))
    assert not (received.cards or received.holds or received.reports or calls)
    failed, = run(seeded_db, inquiry)
    assert [h.code for h in failed.holds] == ["H2"] and calls == ["notice", "notice"]
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, ORG, notice)) == 1
        assert commands.get_request(conn, ORG, notice)["status"] == "awaiting_review"


def test_new_input_during_writing_discards_old_version(seeded_db, monkeypatch):
    upload(f"{EVENT} {QUOTE}")
    with seeded_db.begin() as conn:
        rid = start(conn)

    def write(data):
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 아이가 다쳤어요")
        return dict(text="늦은 답", evidence=[])

    model(monkeypatch, write)
    old, = run(seeded_db, rid)
    assert not (old.cards or old.holds or old.reports)
    urgent, = run(seeded_db, rid)
    assert not urgent.cards and [r.needed for r in urgent.reports] == ["human"]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, ORG, rid)["risk_level"] == "urgent"
        assert conn.scalars(text("SELECT kind FROM cards WHERE request_id=:id"), dict(id=rid)).all() == ["director_report"]


def test_follow_up_after_answer_starts_from_the_new_message(seeded_db):
    """답을 다 받고 이어 쓴 글은 앞 질문을 다시 할 일로 만들지 않아요. 답을 기다리는 동안 더 쓴 글은 모두 할 일이에요."""
    def body(rid):
        with seeded_db.connect() as conn:
            event = SimpleNamespace(org_id=ORG, source_id=rid, input_version=conn.scalar(text(
                "SELECT max(id) FROM request_messages WHERE request_id=:id AND sender_id=:parent"), dict(id=rid, parent=seed.PARENT)))
            return entry._request(conn, event)[1]

    def say(rid, sender, words, status=None):
        with seeded_db.begin() as conn:
            if status:
                conn.execute(text("UPDATE requests SET status=:s WHERE id=:id"), dict(s=status, id=rid))
            commands.append_message(conn, ORG, rid, sender, words)

    with seeded_db.begin() as conn:
        rid = start(conn)
    say(rid, seed.PARENT, "[TEST] 우산도 챙기나요?")
    assert body(rid).answered == 0
    say(rid, seed.TEACHER, "[TEST] 물통만 챙겨 주세요.", "approved")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET status='sent_or_booked' WHERE id=:id"), dict(id=rid))
    say(rid, seed.PARENT, "[TEST] 감사해요. 몇 시에 오나요?")
    say(rid, seed.PARENT, "[TEST] 간식도 있나요?")
    talk = body(rid)
    assert talk[talk.answered:] == "[TEST] 감사해요. 몇 시에 오나요?\n[TEST] 간식도 있나요?"


def test_correction_is_one_internal_review(seeded_db):
    first, _ = upload(f"{EVENT} 2026-12-23(수) [TEST]", kind="schedule")
    second, _ = upload(f"{EVENT} 2026-12-24(목) [TEST]")
    with seeded_db.begin() as conn:
        job = store.enqueue_document(conn, ORG, second["id"], "doc_compare")
        job = job or conn.scalar(text("SELECT id FROM agent_dispatch WHERE source_kind='doc_compare' AND source_id=:doc"),
                                 dict(doc=str(second["id"])))
        facts = [dict(side=side, document_id=str(doc["id"]), value=value)
                 for side, doc, value in (("old", first, "2026-12-23"), ("new", second, "2026-12-24"))]
        check = checks.open_document_check(conn, ORG, job, str(uuid4()), facts, dict(what=EVENT, closed=False))
        assert correction_jobs.enqueue(conn, ORG, check["id"]) == []
        checks.choose_document_check(conn, check["id"], "new", seed.DIRECTOR)
        keys = correction_jobs.enqueue(conn, ORG, check["id"])
        assert len(keys) == 1
        assert correction_jobs.enqueue(conn, ORG, check["id"]) == []
    with patch.object(reply, "correction_text", return_value=f"{EVENT}: 2026-12-23이 아니라 2026-12-24이에요."):
        for key in keys:
            entry.run_dispatch(key)
    with seeded_db.connect() as conn:
        review, = cards.reviews(conn, ORG, keys[0])
        assert not review["card_id"] and review["kind"] == "reply_draft" and review["purpose"] == "correction"
        assert EVENT in review["payload"]["text"] and "2026-12-24" in review["payload"]["text"]


def test_late_reply_checks_input_link_version_and_blank(seeded_db):
    from tests.integration.db.test_a_decisions import prepare

    rid, (cid,), (key,) = prepare(seeded_db)
    with seeded_db.begin() as conn:
        item = store.get_dispatch(conn, ORG, key)
        event = Incident(ORG, rid, "request", rid, item["input_version"], "inquiry", PARENT, "[TEST]")
        req = commands.get_request(conn, ORG, rid)
        card = cards.get_card(conn, ORG, cid)
        events.record(conn, req, "checked", card=card, handoff_reason="ai_timeout")
        claim = Claim(key, item["attempt"])
        draft = CardDraft("reply_draft", "inquiry", dict(text="[TEST] 확인할게요", check_result={"passed": False},
                                                        no_evidence=True, evidence=[]))
        assert not reply.fill_late_draft(conn, event, claim, cid, 1, draft)
        conn.execute(text("UPDATE cards SET draft='{}' WHERE id=:id"), dict(id=cid))
        assert not reply.fill_late_draft(conn, event, claim, uuid4(), 1, draft)
        assert not reply.fill_late_draft(conn, event, claim, cid, 2, draft)
        assert not reply.fill_late_draft(conn, event, Claim(key, claim.attempt + 1), cid, 1, draft)
        assert reply.fill_late_draft(conn, event, claim, cid, 1, draft)
        assert not reply.fill_late_draft(conn, event, claim, cid, 1, draft)
        assert cards.get_card(conn, ORG, cid)["draft"]["text"] == "[TEST] 확인할게요"
        assert store.get_dispatch(conn, ORG, key)["status"] == "held"


def test_deleted_observation_cannot_survive_check(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 친구랑 잘 지냈나요?")
        ref = conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 같이 그림을 그렸어요',:teacher) RETURNING id
        """), dict(org=ORG, room=PARENT.classroom_id, child=seed.CHILD, day=PARENT.today, teacher=seed.TEACHER))

    def write(data):
        assert any(c.get("record_id") == str(ref) for c in data["chunks"])
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE id=:id"), dict(id=ref))
        return dict(text="그림을 그렸어요", evidence=[dict(chunk_id=None, source="daily_record",
                                                      record_id=str(ref), quote="그림을 그렸어요")])

    model(monkeypatch, write)
    result, = run(seeded_db, rid)
    assert [h.code for h in result.holds] == ["H3"]
    assert not result.cards[0].payload["evidence"] and not result.cards[0].payload["text"]


def test_superseded_classification_cannot_lower_risk(seeded_db):
    with seeded_db.begin() as conn:
        rid = start(conn)

    def classify(*_):
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 아이가 다쳤어요")
        return dict(intent="notice")

    assert run(seeded_db, rid, SimpleNamespace(json=classify)) == ()
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, ORG, rid)["intent"] != "notice"
        assert [d["status"] for d in dispatches(conn, rid)] == ["done", "open"]
