"""[TEST] 문의의 원문·질문 위치는 보존하고 답변 모델에만 다른 아이 이름을 가려요."""

import json
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from agents.llm import OpenAIModel
from app.core import config, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import answer, reply_service as reply
from app.modules.orchestration.interfaces import Incident, WorkItem
from app.modules.requests import care_read, commands
from tests.integration.api.test_staff_ask import add_doc
from tests.integration.db.test_a_sources import EVENT, ORG, PARENT, upload
from tests.integration.db.test_cards import BASE, auth

QUOTE = "준비물은 물통"


@pytest.mark.parametrize("use_sources", [False, True])
def test_inquiry_names_are_local_through_search_write_check_and_rewrite(seeded_db, monkeypatch, use_sources):
    upload(f"{EVENT} {QUOTE}")
    prefix = "[TEST] 노을이가 먼저 물었어요. "
    question = f"하늘이가 노을과 바다에게 알릴 {EVENT} 준비물은? a@example.invalid"
    body = prefix + question
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=body, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
        rid = req["id"]
        version = conn.scalar(text("SELECT id FROM request_messages WHERE request_id=:id"), {"id": rid})
        source, = reply.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)
    event = Incident(ORG, rid, "request", rid, version, "inquiry", PARENT, "[TEST]")
    references = dict(memories=[{"content": "노을과 바다에게 안내해요"}], preferences=[{"content": "하늘이의 선택"}],
                      child_notes=[{"detail": {"text": "바다가 물었어요"}}],
                      prior_answer={"id": "노을", "question": question, "answer": "노을과 바다에게 알려요"})
    monkeypatch.setattr(answer, "references", lambda req, **_: references)
    calls, searches = [], []
    read = reply.documents

    def search(conn, org, scope, job, kind, query):
        searches.append(query)
        return read(conn, org, scope, job, kind, query)

    def respond(self, system, user):
        data = json.loads(user)
        calls.append((self.role, system, data))
        if self.role == "CHECKER":
            checks = sum(role == "CHECKER" for role, *_ in calls)
            return dict(passed=checks > 1, issues=[] if checks > 1 else [dict(field="누락", problem="문장을 확인해요")])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)],
                    no_evidence=False, conflict=False)

    monkeypatch.setattr(reply, "documents", search)
    monkeypatch.setattr(reply._Model, "json", respond)
    result = reply.draft_answer(event, WorkItem(1, "inquiry", (len(prefix), len(body))),
                                [source] if use_sources else [])
    assert [role for role, *_ in calls] == ["DOCUMENT", "CHECKER", "DOCUMENT", "CHECKER"]
    for _, system, data in calls:
        first, second = data["question"].removeprefix("하늘이가 ").split("에게 알릴", 1)[0].split("과 ")
        assert first != second and all(t.startswith("⟪") and t.endswith("⟫") for t in (first, second))
        assert data["question"] == f"하늘이가 {first}과 {second}에게 알릴 {EVENT} 준비물은? " + "■" * len("a@example.invalid")
        assert "노을" not in str({k: v for k, v in data.items() if k != "prior_answer"})
        assert "바다" not in system + str(data)
        assert "하늘" in system
        assert data["chunks"][0]["chunk_id"] == source["chunk_id"]
    for role, _, data in calls:
        if role == "DOCUMENT":
            assert data["prior_answer"]["id"] == "노을"
            assert "노을" not in data["prior_answer"]["question"] + data["prior_answer"]["answer"]
            assert "⟪" in str(data["memories"] + data["child_notes"])
    assert not any("노을" in query or "바다" in query for query in searches)
    assert references["prior_answer"]["question"] == question
    assert result.cards[0].payload["evidence"][0]["quote"] == QUOTE
    assert result.cards[0].payload["check_result"]["passed"]
    assert "⟪" not in str(result.cards[0].payload) and "○○" not in str(result.cards[0].payload)
    with seeded_db.connect() as conn:
        original = conn.execute(text("SELECT r.body,m.body FROM requests r JOIN request_messages m "
                                     "ON m.request_id=r.id WHERE r.id=:id"), {"id": rid}).one()
    assert tuple(original) == (body, body)


@pytest.fixture
def sent(monkeypatch):
    """모델에 실제로 넘어간 글을 모으고, 시험이 정한 답을 돌려줘요."""
    seen = SimpleNamespace(calls=[], answer=lambda role, data: {})

    def respond(self, system, user):
        seen.calls.append((self.role, system + user))
        return seen.answer(self.role, json.loads(user))

    monkeypatch.setattr(OpenAIModel, "json", respond)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    return seen


def assert_hidden(sent, *roles):
    assert [role for role, _ in sent.calls] == list(roles)
    for role, seen in sent.calls:
        assert "노을" not in seen and "바다" not in seen, (role, seen[-400:])


def test_extra_reply_hides_other_names_like_the_main_reply(seeded_db, sent):
    from app.modules.orchestration.entry import _extra_reply

    upload(f"{EVENT} {QUOTE}. 노을이와 바다는 먼저 출발해요")
    first = "[TEST] 상담을 신청해요. "
    body = f"{first}하늘이가 노을이랑 갈 {EVENT} 준비물은?"
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="consultation", child_id=seed.CHILD,
                                 body=body, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
        version = conn.scalar(text("SELECT id FROM request_messages WHERE request_id=:id"), {"id": req["id"]})
        source, = reply.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)
    event = Incident(ORG, req["id"], "request", req["id"], version, "consultation", PARENT, "[TEST]")

    def answer_with_names(role, data):
        if role == "CHECKER":
            return dict(passed=True, issues=[])
        content = data["chunks"][0]["content"]
        return dict(text=f"{content}.", evidence=[dict(chunk_id=source["chunk_id"], quote=content)],
                    no_evidence=False, conflict=False)

    sent.answer = answer_with_names
    result = _extra_reply(event, WorkItem(2, "inquiry", (len(first), len(body))), [source])
    assert_hidden(sent, "DOCUMENT", "CHECKER")
    assert all("하늘" in seen for _, seen in sent.calls)
    payload = result.cards[0].payload
    assert payload["check_result"]["passed"] and "노을이와 바다는" in payload["text"]
    assert "노을이와 바다는" in payload["evidence"][0]["quote"] and "⟪" not in str(payload)


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_care_reading_hides_other_names_and_keeps_the_written_value(db_client, seeded_db, sent, monkeypatch, design):
    from tests.integration.db.test_care_read import run_note, submit

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    rid = submit(db_client, "pickup", "[TEST] 노을이 이모가 하늘이를 데리러 가요. 바다도 같이 가요.")
    sent.calls.clear()
    sent.answer = lambda role, data: dict(pickup_relation=data["body"].removeprefix("[TEST] ").split("가 하늘")[0])
    if design == "a":
        run_note(rid)
    else:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE requests SET care_detail=care_detail-'ai_read_fields'-'pickup_relation' WHERE id=:id"),
                         {"id": rid})
        care_read.read_care(rid)
    assert_hidden(sent, "SUPERVISOR")
    assert "하늘이를" in sent.calls[0][1]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, ORG, UUID(rid))["care_detail"]["pickup_relation"] == "노을이 이모"


@pytest.mark.parametrize("path", ["slots", "first_offer", "staff"])
def test_consultation_time_reading_hides_other_names(db_client, seeded_db, sent, monkeypatch, path):
    from app.modules.consultations import ports as schedule, slots
    from tests.integration.db.test_consultations import future_day, new_request

    body = "[TEST] 노을이가 하원한 뒤 오후에 하늘이 상담이요. 바다랑 겹치지 않게요"
    sent.answer = lambda role, data: dict(part_of_day="pm")
    with seeded_db.begin() as conn:
        rid = new_request(conn)
        conn.execute(text("UPDATE requests SET body=:body WHERE id=:id"), {"body": body, "id": rid})
        req = commands.get_request(conn, ORG, rid)
        if path == "slots":
            wish = slots.read_preference(slots.nameless(conn, req, body), datetime.now(KST))
            rows = schedule.available(conn, ORG, req, seed.TEACHER, future_day(), wish)
            assert rows and all(row["start"].astimezone(KST).hour >= 12 for row in rows)
        elif path == "first_offer":
            card = conn.execute(text("INSERT INTO cards(org_id,request_id,kind,status,assignee_id,draft) "
                                     "VALUES (:org,:id,'consult_slots','pending',:teacher,'{}') RETURNING *"),
                                dict(org=ORG, id=rid, teacher=seed.TEACHER)).mappings().one()
            wish = slots.read_preference(slots.wish_text(conn, req), datetime.now(KST))
            slots.propose_slots(conn, req, card, seed.TEACHER, explicit=wish)
    if path == "staff":
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
        sent.answer = lambda role, data: dict(jobs=["consultation"], part_of_day="pm")
        response = db_client.post(f"{BASE}/staff/instructions", headers=auth(seed.TEACHER), json=dict(
            classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD), body=body, client_request_id=str(uuid4())))
        assert response.status_code == 200, response.text
        sent.calls = [call for call in sent.calls if slots.PREFERENCE_PROMPT in call[1]]
    assert_hidden(sent, "SUPERVISOR")


def test_staff_question_hides_child_names_and_restores_the_answer(seeded_db, sent, monkeypatch):
    from app.modules.documents.staff_ask import ask

    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    quote = "노을이와 바다는 수건을 챙겨요"
    add_doc("db", quote)
    queries = []

    def respond(role, data):
        if role == "GATHER":
            queries.append(data["question"])
            return dict(calls=[dict(tool="documents", args=dict(doc_type="notice", query=data["question"]))],
                        done=bool(data["found"]))
        if role == "CHECKER":
            return dict(passed=True, issues=[])
        chunk = data["chunks"][0]
        return dict(text=chunk["content"], evidence=[dict(chunk_id=chunk["chunk_id"], quote=chunk["content"])],
                    no_evidence=False, conflict=False)

    sent.answer = respond
    result = ask(users.get_user(seed.TEACHER), "[TEST] 노을이가 챙길 수건은?")
    assert_hidden(sent, *["GATHER"] * len(queries), "DOCUMENT", "CHECKER")
    assert result["answer"] == quote and len(result["evidence"]) == 1


def test_written_consultation_summary_hides_other_names_and_restores_them(db_client, seeded_db, sent, monkeypatch):
    transcript = "교사: 하늘이가 노을이와 다퉜어요. 보호자: 바다에게도 물어볼게요."
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a", consultation_analyzer="openai"))
    sent.answer = lambda role, data: dict(summary=data["transcript"], parent_concerns=[], agreed_actions=[],
                                          sensitive_mentions=[], follow_up_date=None)
    response = db_client.post(f"{BASE}/staff/instructions", headers=auth(seed.TEACHER), json=dict(
        work_type="consult_summary", classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD),
        body="[TEST] 면담 요약을 준비해 주세요", client_request_id=str(uuid4()), transcript=transcript))
    assert response.status_code == 200, response.text
    with seeded_db.connect() as conn:
        content = conn.scalar(text("SELECT content FROM consultation_notes"))
    assert_hidden(sent, "DOCUMENT")
    assert "하늘이가" in sent.calls[0][1] and content["summary"] == transcript


@pytest.mark.parametrize("name,question,quote", [
    ("여름", "[TEST] 여름 방학 언제예요?", "여름 방학은 7월 20일부터예요"),
    ("하늘", "[TEST] 하늘 보기 활동 준비물은?", "하늘 보기 활동에는 돋보기를 챙겨요"),
])
def test_staff_question_with_a_name_like_common_word_keeps_search_and_answer(seeded_db, sent, monkeypatch, name, question, quote):
    from app.modules.documents import search, staff_ask

    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    add_doc("db", quote)
    queries = []

    def find(user, org, kind, query, **options):
        queries.append(query)
        return search.search_documents(user, org, kind, query, **options)

    def respond(role, data):
        if role == "GATHER":
            return dict(calls=[dict(tool="documents", args=dict(doc_type="notice", query=data["question"][7:-1]))], done=True)
        if role == "CHECKER":
            return dict(passed=True, issues=[])
        chunk = data["chunks"][0]
        return dict(text=chunk["content"], evidence=[dict(chunk_id=chunk["chunk_id"], quote=chunk["content"])],
                    no_evidence=False, conflict=False)

    monkeypatch.setattr(staff_ask, "search_documents", find)
    sent.answer = respond
    results = []
    for roster in ([], [name]):  # 명부에 그 낱말이 없을 때와 아이 이름으로 있을 때
        monkeypatch.setattr(staff_ask, "other_child_names", lambda *_: roster)
        results.append(staff_ask.ask(users.get_user(seed.TEACHER), question))
    assert results[0] == results[1] and results[1]["answer"] == quote and len(results[1]["evidence"]) == 1
    assert queries == [question[7:-1]] * 2
    assert "⟪아이1⟫" in sent.calls[3][1] and question not in sent.calls[3][1]


@pytest.mark.parametrize("child", [seed.CHILD, None])
def test_staff_instruction_hides_names_and_keeps_jobs_and_target(db_client, seeded_db, sent, monkeypatch, child):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    quote = "노을이와 바다는 수건을 챙겨요"
    add_doc("db", quote)
    body = "[TEST] 하늘이와 노을이가 챙길 수건은? 바다도 알려 주세요"

    def respond(role, data):
        if role == "SUPERVISOR":
            return dict(jobs=["inquiry"])
        if role == "GATHER":
            return dict(calls=[dict(tool="documents", args=dict(doc_type="notice", query=data["question"]))],
                        done=bool(data["found"]))
        if role == "CHECKER":
            return dict(passed=True, issues=[])
        chunk = data["chunks"][0]
        return dict(text=chunk["content"], evidence=[dict(chunk_id=chunk["chunk_id"], quote=chunk["content"])],
                    no_evidence=False, conflict=False)

    sent.answer = respond
    response = db_client.post(f"{BASE}/staff/instructions", headers=auth(seed.TEACHER), json=dict(
        classroom_id=str(seed.CLASS_STAR), child_id=child and str(child), body=body, client_request_id=str(uuid4())))
    assert response.status_code == 200, response.text
    gathers = sum(role == "GATHER" for role, _ in sent.calls)
    assert gathers
    assert_hidden(sent, "SUPERVISOR", *["GATHER"] * gathers, "DOCUMENT", "CHECKER")
    assert all(("하늘" in seen) == bool(child) for role, seen in sent.calls if role in ("SUPERVISOR", "GATHER"))
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT d.work_type,d.child_id,r.payload FROM agent_dispatch d JOIN agent_reviews r "
                                 "ON r.dispatch_id=d.id WHERE d.source_id=:id"), {"id": response.json()["source_id"]}).all()
    assert [(row.work_type, row.child_id) for row in rows] == [("inquiry", child)]
    assert quote in json.dumps(rows[0].payload, ensure_ascii=False) and "⟪" not in str(rows[0].payload)


def test_missed_posts_summary_hides_names_and_restores_them(db_client, seeded_db, sent):
    body = "[TEST] 노을이와 바다가 하늘이 생일 선물을 골랐어요"
    with seeded_db.begin() as conn:
        conn.execute(text("INSERT INTO feed_posts(org_id,classroom_id,author_id,lane,body,status) "
                          "VALUES (:org,:room,:author,'class',:body,'published')"),
                     dict(org=ORG, room=seed.CLASS_STAR, author=seed.PARENT, body=body))
    sent.answer = lambda role, data: dict(summary=[data["posts"][-1]["body"], "둘째 줄", "셋째 줄"])
    response = db_client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/missed", headers=auth(seed.PARENT))
    assert response.status_code == 200, response.text
    assert_hidden(sent, "DOCUMENT")
    assert response.json()["status"] == "ok" and response.json()["summary"][0] == body
