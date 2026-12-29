"""비교용 공통 층의 권한·행동·재배정·계측 계약을 외부 호출 없이 확인해요."""

import json
from dataclasses import replace
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agents.compare.registry import TOOLS, Scope, Toolbox, event_check, group_inquiries
from agents.compare.supervisor import Design, Event, supervise
from agents.compare.worker import MAX_STEPS, Role, Trace
from agents.graphs import answer
from agents.llm import ModelError
from app.modules.documents import compare_review, embedding
from tools.eval_compare import env

SCOPE = Scope("org", "room", "teacher", env.START, env, "child", "parent")
DONE = {"done": True}
TOOLS_A = ("hold", "report_to_supervisor", "write_card", "forecast", "law_article")
DESIGN = Design({"one": Role("첫 업무", TOOLS_A), "two": Role("둘째 업무", ("write_card",))},
                {"check": "one", "fix": "two", "inquiry": "one", "consultation": "one"})
EVENT = Event("ev", "행사 점검", triggers=("check",))


def call(name, **args):
    return {"tool": name, "args": args}


def card(text):
    return call("write_card", kind="reply_draft", payload={"text": text})


def scripted(*actions):
    replies = iter(actions)

    def respond(system, user):
        action = next(replies)
        if isinstance(action, Exception):
            raise action
        return action

    return lambda role, calls: SimpleNamespace(json=respond)


def run(*actions, event=EVENT, design=DESIGN, **options):
    return supervise(design, event, SCOPE, None, scripted(*actions), **options)


def test_registry_rejects_extra_scope_and_foreign_tools_before_query():
    engine = MagicMock()
    box = Toolbox(SCOPE, engine, EVENT, Trace("one", None), ("documents", "write_card", "forecast"))
    assert all(spec["args"]["additionalProperties"] is False for spec in box.specs())
    assert len(TOOLS) == 21
    for key in ("org_id", "classroom_id", "child_id", "guardian_id", "today"):
        with pytest.raises(ValueError):
            box.call("documents", {"doc_type": "notice", "query": "행사", key: "other"})
        with pytest.raises(ValueError):
            box.call("write_card", {"kind": "reply_draft", "payload": {"nested": [{key: "other"}]}})
    with pytest.raises(ValueError):
        box.call("forecast", {"date": "2026-12-13"})
    with pytest.raises(ValueError):
        box.call("consult_slots", {"date": "2026-12-10"})
    engine.connect.assert_not_called()
    with pytest.raises(PermissionError):
        box.call("documents", {"doc_type": "notice", "query": "행사"})
    params = engine.connect.return_value.__enter__.return_value.execute.call_args.args[1]
    assert (params["org"], params["class"], params["child"], params["parent"], params["today"]) == (
        "org", "room", "child", "parent", env.START.date())


def test_dedup_sort_keys_invalid_action_and_step_limit():
    action = card("문안")
    result = run(action, call("write_card", payload={"text": "문안"}, kind="reply_draft"),
                 call("other"), {"tool": "hold", "args": []}, *([action] * 5))
    assert len(result["calls"]) == len(result["tools"]) == MAX_STEPS == 8
    assert [t["status"] for t in result["tools"][:4]] == ["ok", "repeat", "error", "error"]
    assert result["dispatches"][0]["end"] == "step_limit"
    assert len(result["cards"]) == 1
    assert result["cards"][0]["child_id"] == "child"
    assert result["cards"][0]["status"] == "pending"


def test_staff_report_reassigned_once_with_hold_and_original_output():
    result = run({"jobs": ["check"]}, call("hold", reason="두 날짜"),
                 call("report_to_supervisor", reason="36과 55 충돌", needed="fix"), DONE,
                 {"jobs": ["fix", "check"]}, card("확인 후 정정"), DONE, event=Event("ev", "행사"))
    assert result["handoffs"] == [{"event_id": "ev", "from": "one", "to": "two", "job": "fix"}]
    assert result["reports"][0]["reason"] == "36과 55 충돌"
    assert result["holds"] == [{"event_id": "ev", "reason": "두 날짜"}]
    assert result["groups"][0]["card_indices"] == [0]
    assert result["cards"][0]["draft"] == {"text": "확인 후 정정"}
    assert len(result["calls"]) == 7


def test_parent_classification_preserves_type_and_urgent_stops_all_work():
    event = Event("p", "아이가 다쳤어요", ("inquiry",), ("fix",))
    result = run({"risk_level": "normal", "urgency": "normal", "type": "complaint"}, event=event)
    assert result["classifications"]["inquiry"]["risk_level"] == "urgent"
    assert result["escalations"][0]["reason"] == "urgent"
    assert not result["dispatches"] and not result["cards"] and not result["tools"]
    assert [c["role"] for c in result["calls"]] == ["SUPERVISOR"]


def test_multi_request_same_actor_runs_once_and_human_report_is_not_a_handoff():
    event = Event("p", "질문과 상담", ("inquiry", "consultation"))
    result = run({"risk_level": "uncertain"}, {"risk_level": "normal"},
                 call("report_to_supervisor", reason="판단 필요", needed="human"), DONE, event=event)
    assert result["dispatches"] == [{"actor": "one", "jobs": ["inquiry", "consultation"], "end": "done"}]
    assert result["holds"] and result["escalations"] and not result["handoffs"]


def test_independent_workers_run_in_parallel_and_keep_both_cards():
    barrier = Barrier(2, timeout=5)

    def reply(system, user):
        data = json.loads(user)
        if data["history"]:
            return DONE
        assert "공통 규칙" in system
        barrier.wait()
        return card(data["jobs"][0])

    result = supervise(DESIGN, replace(EVENT, triggers=("check", "fix")), SCOPE, None,
                       lambda role, calls: SimpleNamespace(json=reply))
    assert not result["handoffs"] and not result["failures"]
    assert [c["draft"]["text"] for c in result["cards"]] == ["check", "fix"]
    assert result["groups"][0]["card_indices"] == [0, 1]


def test_failure_injection_unrelated_call_and_model_fallback_are_distinct():
    design = replace(DESIGN, relevant={"inquiry": ("forecast", "write_card")})
    result = run(ModelError("failed"), call("forecast", date="2026-12-10"), call("law_article", key="infection"),
                 card("별도 초안"), DONE, event=Event("p", "질문", ("inquiry",)), design=design, fail_tool="forecast")
    assert [r["status"] for r in result["tools"]] == ["error", "irrelevant", "ok"]
    assert result["failure_count"] == 2 and result["fallback_count"] == 1
    assert result["cards"][0]["draft"]["text"] == "별도 초안"
    assert result["seconds"] >= 0 and all(t["seconds"] >= 0 for t in result["tools"])


def test_transport_attempts_and_usage_are_preserved_without_double_counting():
    usage = dict(prompt_tokens=37, completion_tokens=8, cached_tokens=10, total_tokens=45)

    def factory(role, calls):
        calls.extend([dict(role=role, error_class="TimeoutError", seconds=1),
                      dict(role=role, returned_model="fake", usage=usage, seconds=2)])
        return SimpleNamespace(json=lambda system, user: DONE)

    result = supervise(DESIGN, EVENT, SCOPE, None, factory)
    first, second = result["calls"]
    assert first["prompt_tokens"] is None and result["failure_count"] == 1
    assert second["actor"] == "one" and second["role"] == "GATHER"
    assert second["prompt_tokens"] == 37 and second["returned_model"] == "fake"
    assert second["usage"] == usage


def test_event_dates_weekday_and_inquiry_groups():
    sources = [{"source": "schedule", "id": 55, "content": "## 과학관 12/07~12/11\n12/10(목) 과학관"},
               {"source": "notice", "id": 36, "content": "2026-12-10(목) 과학관"},
               {"source": "daily_note", "id": "n", "content": "과학관은 12월 10일 목요일이에요."}]
    assert event_check(sources, "과학관", SCOPE.today)["conflicts"] == []
    sources[1]["content"] = "2026-12-11(금) 과학관"
    sources[2]["content"] = "과학관은 12월 10일 금요일이에요."
    result = event_check(sources, "과학관", SCOPE.today)
    assert {c["kind"] for c in result["conflicts"]} == {"date", "weekday"}
    assert {f["id"] for f in result["facts"]} == {55, 36, "n"}
    assert group_inquiries([dict(id=1, topic_key="meal"), dict(id=2, topic_key=None, body="급식")]) == [
        {"topic": "meal", "count": 2, "request_ids": ["1", "2"]}]


def test_multiword_calendar_and_event_dates_require_all_words_on_the_same_date_line():
    box = Toolbox(SCOPE, None, EVENT, Trace("one", None), ("calendar", "event_check"))
    chunks = [{"source": "schedule", "id": 55, "content": "12/10(목) 과학관(가상) 견학\n12/12 과학관 휴관"},
              {"source": "notice", "id": 29, "content": "12/07 과학관\n12/08 다른 견학"},
              {"source": "notice", "id": 38, "content": "12/10 과학관 체험비"}]
    notes = [dict(id="n", note_date=SCOPE.today,
                  content={"items": [{"key": "supplies", "value": "내일 견학·과학관 준비물"}]})]
    box._rows = lambda sql, **kwargs: notes if "daily_notes" in sql else chunks
    for query in ("과학관 견학", "견학·과학관", "과학관(견학)"):
        assert box.calendar(query) == chunks[:2]
        result = box.event_check(query)
        assert not result["conflicts"] and [f["id"] for f in result["facts"]] == [55, "n"]
    assert not box.calendar("()·") and not box.event_check("과학관 소풍")["facts"]


def test_multiword_documents_filter_before_ranking(monkeypatch):
    monkeypatch.setattr(embedding, "enabled", lambda: False)
    monkeypatch.setattr(compare_review, "annotate", lambda conn, org, rows, **_: rows)  # 엇갈린 줄은 DB 시험에서 본다
    engine = MagicMock()
    box = Toolbox(replace(SCOPE, guardian_id=None), engine, EVENT, Trace("one", None), ("documents",))
    chunks = [dict(id=i, content="과학관 안내") for i in range(10)]
    chunks.append(dict(id=55, content="과학관(가상)·견학"))
    box._rows = lambda sql, **kwargs: chunks
    rows = engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value
    rows.all.return_value = [dict(chunk_id=c["id"], document_title="과학관 견학", location="", content=c["content"],
                                  effective_from=None, vector_score=1 if c["id"] != 55 else 0) for c in chunks]
    assert [c["chunk_id"] for c in box.documents("schedule", "견학·과학관")] == [55]
    assert box.documents("schedule", "과학관 소풍") == []


def test_unverified_slot_and_bad_route_do_not_create_a_booking():
    result = run(call("write_card", kind="consult_slots", payload={"slots": ["10:00"]}), DONE)
    assert result["tools"][0]["status"] == "error" and not result["cards"]
    result = run({"jobs": ["unknown"]}, event=Event("s", "지시"))
    assert result["escalations"] and not result["dispatches"]
    assert result["fallbacks"] == [{"kind": "assignment", "reason": "unknown_job",
                                    "proposal": {"jobs": ["unknown"]}, "fallback": ["human"]}]


def test_assignment_records_rejection_without_free_text_and_uses_valid_needed():
    for response, reason, proposal in [
        ({"jobs": ["two"]}, "actor_instead_of_job", {"jobs": ["two"]}),
        ({"jobs": []}, "empty_jobs", {"jobs": []}),
        ({"jobs": "010-1234-5678"}, "invalid_jobs", {"jobs": "[가림]"}),
        ({"job": "fix", "text": "비공개"}, "missing_jobs", {"job": "fix"}),
        ({"jobs": ["fix", {"child_id": "비공개"}]}, "unknown_job", {"jobs": ["fix", "<dict>"]}),
        (ModelError("비공개", format=True), "invalid_json", None),
        (ModelError("비공개"), "model_error", None),
    ]:
        result = run(call("report_to_supervisor", reason="재배정", needed="fix"), DONE, response, DONE)
        assert result["fallbacks"] == [{"kind": "assignment", "reason": reason,
                                        "proposal": proposal, "fallback": ["fix"]}]
        assert result["handoffs"][0]["job"] == "fix" and result["fallback_count"] == 1


def test_assignment_offers_only_job_codes_and_keeps_human_priority():
    def reply(system, user):
        data = json.loads(user)
        assert data["jobs_available"] == list(DESIGN.routes) and "routes" not in data
        return {"jobs": ["check", "human"]}

    result = supervise(DESIGN, Event("s", "지시"), SCOPE, None, lambda role, calls: SimpleNamespace(json=reply))
    assert result["escalations"] and not result["dispatches"] and not result["fallbacks"]


def test_answer_fallback_distinguishes_empty_search_writer_shape_and_transport():
    for found, responses, problem, attempts in [
        (False, [], answer.NOTHING_FOUND, []),
        (True, [{"text": "비공개", "evidence": "비공개"}] * 2, answer.WRITE_FAILED,
         [{"text": "str", "evidence": "str"}] * 2),
        (True, [ModelError("비공개")], answer.WRITE_FAILED, ["model_error"]),
    ]:
        trace = Trace("one", scripted(*responses))
        box = Toolbox(SCOPE, None, EVENT, trace, ("draft_answer",))
        if found:
            box._collect([dict(chunk_id=55, content="자료", score=1.0)])
        box.draft_answer()
        assert trace.fallbacks == [{"kind": "draft_answer", "reason": problem,
                                    "candidates": int(found), "attempts": attempts}]
        assert len(trace.cards) == 1 and "비공개" not in json.dumps(trace.cards, ensure_ascii=False)


def test_note_relative_day_uses_date_written_and_unzoned_clock_is_rejected():
    sources = [{"source": "schedule", "id": 55, "content": "12/10(목) 과학관"},
               {"source": "daily_note", "id": "n", "content": "내일 과학관에 가요.",
                "note_date": SCOPE.day("2026-12-08", before=1)}]
    assert event_check(sources, "과학관", SCOPE.today)["conflicts"][0]["dates"] == ["2026-12-09", "2026-12-10"]
    with pytest.raises(ValueError):
        replace(SCOPE, now=env.START.replace(tzinfo=None))


def test_scoped_summary_uses_injected_model_and_does_not_expose_transcript_to_worker():
    scope = replace(SCOPE, guardian_id=None, transcript="교사: 기침약 이야기를 들었어요.")
    event = replace(EVENT, triggers=("summary",))
    design = Design({"one": Role("요약", ("summarize_consultation",))}, {"summary": "one"})
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value = [{"allowed": 1}]

    def factory(role, calls):
        def respond(system, user):
            payload = json.loads(user)
            if role == "DOCUMENT":
                assert payload["transcript"] == scope.transcript
                return {"summary": "건강 언급", "sensitive_mentions": [{"kind": "health"}]}
            assert scope.transcript not in user
            return DONE if payload["history"] else call("summarize_consultation")
        return SimpleNamespace(json=respond)

    result = supervise(design, event, scope, engine, factory)
    assert [c["role"] for c in result["calls"]] == ["GATHER", "DOCUMENT", "GATHER"]
    assert result["cards"][0]["draft"]["sensitive_mentions"] == [{"kind": "health"}]
    assert scope.transcript not in json.dumps(result, ensure_ascii=False)
