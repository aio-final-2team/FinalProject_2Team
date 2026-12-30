"""[TEST] A 경로 병렬 항목의 실패·시간 초과 뒤 교사 검토 상태를 확인한다."""

import json
import os
import time
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from sqlalchemy import text

from app.core import config
from app.modules.orchestration import entry
from app.modules.orchestration.interfaces import CardDraft, RoleResult
from app.modules.requests import runner
from tests.integration.db.test_a_reply import model, run, run_all, start
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_request_lock_timeout import cards_of, handoff_reasons

TESTED_BASE = "기준 develop 58ef61983 + 이 브랜치의 시험 파일"


def _evidence(case, commit, failure, expected, actual, elapsed, passed):
    folder = os.getenv("T47_EVIDENCE_OUT")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / f"{case}.json").write_text(json.dumps({
        "case_id": case, "commit": commit, "injected_failure": failure, "expected": expected,
        "actual": actual, "elapsed_seconds": round(elapsed, 3), "passed": passed,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _request(seeded_db, kind="inquiry", body="[TEST] 겨울방학 일정 알려 주세요"):
    with seeded_db.begin() as conn:
        return start(conn, kind, body)


def _cited_answer(data):
    source = next(chunk for chunk in data["chunks"] if "물통" in chunk["content"])
    return {"text": "[TEST] 자료에는 물통을 챙기라고 적혀 있어요.",
            "evidence": [{"chunk_id": source["chunk_id"], "quote": "물통"}], "no_evidence": False}


def _snapshot(seeded_db, rid):
    cards = cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        sent = conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id AND sender_type='agent'"),
                           {"id": rid})
        dispatches = conn.execute(text("SELECT seq,work_type,status FROM agent_dispatch WHERE incident_id=:id ORDER BY seq NULLS FIRST"),
                                  {"id": rid}).mappings().all()
        reviews = conn.execute(text("""SELECT d.seq,r.kind,r.payload,r.card_id FROM agent_reviews r
            JOIN agent_dispatch d ON d.id=r.dispatch_id WHERE d.incident_id=:id ORDER BY d.seq,r.id"""),
                               {"id": rid}).mappings().all()
    return {"card_count": len(cards), "cards": [{"status": c["status"], "draft": c["draft"],
                                                   "check_result": c["check_result"]} for c in cards],
            "dispatches": [dict(row) for row in dispatches],
            "reviews": [dict(seq=row["seq"], kind=row["kind"], payload=row["payload"],
                             public_card=row["card_id"] is not None) for row in reviews], "sent": bool(sent)}


def test_a_search_failure_leaves_one_empty_teacher_card(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    model(monkeypatch, lambda _: {"text": "[TEST] 자료 확인 답변", "evidence": [], "no_evidence": True})
    rid = _request(seeded_db)
    def broken(*_args, **_kwargs):
        raise RuntimeError("[TEST] 자료 검색 실패")
    monkeypatch.setattr("app.modules.documents.ports.documents", broken)
    started = time.monotonic()
    run(seeded_db, rid)
    actual = _snapshot(seeded_db, rid)
    passed = actual["card_count"] == 1 and not actual["cards"][0]["draft"].get("text") and not actual["sent"]
    _evidence("search_failure", TESTED_BASE, "자료 검색 예외", "카드 1장·빈 초안·미발송", actual,
              time.monotonic() - started, passed)
    assert passed, actual


def test_a_memory_failure_is_characterized_without_fake_warning(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    upload("겨울방학 준비물은 물통입니다.")
    model(monkeypatch, _cited_answer)
    rid = _request(seeded_db, body="[TEST] 겨울방학 준비물은 무엇인가요?")
    attempted = []
    def broken(*_args, **_kwargs):
        attempted.append(True)
        raise RuntimeError("[TEST] 기억 읽기 실패")
    monkeypatch.setattr("app.modules.memories.memories.load_tones", broken)
    monkeypatch.setattr("app.modules.memories.memories.load_preferences", broken)
    started = time.monotonic()
    run(seeded_db, rid)
    actual = _snapshot(seeded_db, rid)
    has_text = bool(actual["cards"] and actual["cards"][0]["draft"].get("text"))
    marker = bool(actual["cards"] and actual["cards"][0]["check_result"].get("memory_unavailable"))
    passed = actual["card_count"] == 1 and has_text and not marker and bool(attempted)
    actual["memory_reader_called"] = bool(attempted)
    _evidence("memory_failure", TESTED_BASE, "기억 조회 함수가 예외를 던짐", "문서 근거 초안 유지·memory_unavailable 표시 없음", actual,
              time.monotonic() - started, passed)
    assert passed, actual


def test_a_late_writer_response_does_not_create_a_second_card(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid = _request(seeded_db)
    entered, release = Event(), Event()
    from app.modules.documents import reply_service
    original = reply_service.draft_answer
    def slow(*args):
        entered.set()
        release.wait(8)
        return original(*args)
    monkeypatch.setattr(reply_service, "draft_answer", slow)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 1)
    started = time.monotonic()
    try:
        run(seeded_db, rid)
        assert entered.wait(4)
        first = _snapshot(seeded_db, rid)
        release.set()
        time.sleep(0.4)
        actual = _snapshot(seeded_db, rid)
        passed = first["card_count"] == actual["card_count"] == 1 and handoff_reasons(seeded_db, rid) == ["ai_timeout"]
        _evidence("late_writer", TESTED_BASE, "작성 응답 1초 제한 초과", "ai_timeout 카드 1장 유지", actual,
                  time.monotonic() - started, passed)
        assert passed, actual
    finally:
        release.set()


def test_a_split_failure_only_hands_off_failed_item(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    upload("겨울방학 준비물은 물통입니다.")
    with seeded_db.connect() as conn:
        chunk_id = conn.scalar(text("SELECT id FROM document_chunks WHERE content LIKE '%물통%' ORDER BY id LIMIT 1"))
    assert chunk_id is not None
    body = "[TEST] 다음 주 상담 부탁드려요. 겨울방학 준비물 알려 주세요."
    rid = _request(seeded_db, kind="consultation", body=body)
    consultation_entered = Event()
    def failed_slots(*_args, **_kwargs):
        consultation_entered.set()
        raise RuntimeError("[TEST] 상담 항목 실패")
    def reply_after_parallel_start(event, item, _sources):
        assert consultation_entered.wait(3), "상담 항목이 나란히 실행되지 않았어요"
        return RoleResult(item, cards=(CardDraft("reply_draft", "inquiry", {
            "text": "[TEST] 자료에는 물통을 챙기라고 적혀 있어요.",
            "evidence": [{"chunk_id": chunk_id, "quote": "물통"}],
            "no_evidence": False, "conflict": False, "partial": False,
            "check_result": {"passed": True, "issues": [], "attempt": 1},
        }),))
    monkeypatch.setattr("app.modules.requests.requests._slot_candidates", failed_slots)
    monkeypatch.setattr(entry, "_extra_reply", reply_after_parallel_start)
    started = time.monotonic()
    pieces = [dict(quote="[TEST] 다음 주 상담 부탁드려요.", work_type="consultation", child_info=None),
              dict(quote="겨울방학 준비물 알려 주세요.", work_type="inquiry", child_info=None,
                   topic_key="belongings")]
    plan = SimpleNamespace(json=lambda *_: {"intent": "ask", "urgency": "normal", "risk_level": "normal",
                                           "child_info": None, "out_of_scope_kind": None, "items": pieces})
    run_all(seeded_db, rid, plan)
    actual = _snapshot(seeded_db, rid)
    dispatch_states = {row["seq"]: row["status"] for row in actual["dispatches"] if row["seq"] is not None}
    inquiry = [row for row in actual["reviews"] if row["seq"] == 2 and row["kind"] == "reply_draft"]
    failed_review = [row for row in actual["reviews"] if row["seq"] == 1 and row["kind"] == "needs_info" and row["public_card"]]
    passed = (actual["card_count"] == 1 and actual["cards"][0]["status"] == "pending"
              and not actual["cards"][0]["draft"].get("text") and len(failed_review) == 1
              and dispatch_states == {1: "failed", 2: "done"} and consultation_entered.is_set()
              and len(inquiry) == 1 and inquiry[0]["payload"].get("text") == "[TEST] 자료에는 물통을 챙기라고 적혀 있어요."
              and inquiry[0]["payload"].get("evidence_ids") == [chunk_id]
              and inquiry[0]["public_card"] is False and not actual["sent"])
    _evidence("split_one_failure", TESTED_BASE, "상담 항목에서 조회 예외", "실패 카드 1장; 문의 초안은 항목 검토에 유지; 미발송",
              actual, time.monotonic() - started, passed)
    assert passed, actual
