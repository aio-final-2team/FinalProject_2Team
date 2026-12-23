"""LangGraph 요청 입구. REQUEST_AGENT=app.modules.requests.graph_agent:run_request 로 선택한다."""

from app.modules.memories.records import draft_run, observed_model, dialogue_read
import logging
import os
from types import SimpleNamespace
from datetime import datetime
from uuid import UUID

from sqlalchemy import text

from agents.graphs.request import build_graph
from agents.guardrails.sensitive import mask_sensitive
from app.core import config
from app.core.db import database_url, transaction
from app.core.schedule import KST
from app.modules.orchestration import store
from app.modules.requests import audit, supervisor
from app.modules.requests.agent_stub import run_request as prepare_request

log = logging.getLogger(__name__)


def thread_id(request_id) -> str:
    """원문·학부모 정보 없이 요청 UUID로 같은 체크포인트를 찾는다."""
    return f"request:{UUID(str(request_id))}"


def _route_request(request_id):
    with transaction() as connection:
        return connection.scalar(text("SELECT type FROM requests WHERE id=:id"), {"id": request_id})


def _prepare_card(request_id, route, answer=None, classification=None):
    from app.modules.cards.commands import link_legacy_thread
    prepare_request(UUID(request_id), prepared_answer=answer, prepared_fields=classification)
    with transaction() as connection:
        return link_legacy_thread(connection, request_id, route, thread_id(request_id))


class Gathered(list):
    """자료 찾는 AI가 모은 근거 조각. 협업 그래프는 조각 목록을 그대로 작성 노드에 넘기므로, 법령을 못 가져왔는지도
    목록에 실어 카드까지 보낸다(체크포인트에는 남지 않음)."""

    def __init__(self, chunks, law_unchecked=False):
        super().__init__(chunks)
        self.law_unchecked = law_unchecked


def _request_context(request_id):
    from app.modules.documents.ports import other_child_names

    with transaction() as connection:
        req = connection.execute(text("""
            SELECT r.id,r.type,r.body,r.org_id,r.classroom_id,r.requester_id,r.child_id,r.created_at,
                   (SELECT c.display_name FROM children c WHERE c.org_id=r.org_id AND c.id=r.child_id) AS child_name,
                   (SELECT s.user_id FROM classroom_staff s
                    JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
                    WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id
                      AND u.role='teacher' AND u.is_active
                      AND (s.valid_from IS NULL OR s.valid_from<=:today)
                      AND (s.valid_to IS NULL OR s.valid_to>=:today)
                    ORDER BY s.is_homeroom DESC,s.created_at,s.user_id LIMIT 1) AS teacher_id
            FROM requests r WHERE r.id=:id
        """), {"id": request_id, "today": datetime.now(KST).date()}).mappings().one()
        return dict(req, model_names=other_child_names(connection, req))


def _masked(req, role, observe=False):
    """다른 아이 이름을 가린 모델. 기록은 가림 모델 바깥에서 감싼다."""
    from agents.graphs import answer as answer_graph
    from app.modules.documents.answer import protected_names, request_who

    model = supervisor.RequestModel(answer_graph.OpenAIModel(role), req.get("model_names", ()),
                                    protected=protected_names(request_who(req)))
    return observed_model(model, role="checker" if role == "CHECKER" else "writer") if observe else model


def _high_risk_request(request_id, *, body=None):
    req = _request_context(request_id)
    body = req["body"] if body is None else body
    return audit.classify(req, body, request_id)


def _search_request(request_id):
    from agents.graphs.answer import PERSONAL, gather_on
    from agents.graphs.gather import gather
    from agents.graphs.search_audit import gathered
    from app.modules.documents.answer import (asked_on, graph_enabled, daily_note_chunks, daily_record_chunks,
                                              request_who)
    from app.modules.documents.tools import RequestToolbox
    from app.modules.documents.search import search_documents
    from app.modules.documents.public_sources import question_forecast

    req = _request_context(request_id)
    if req["type"] == "inquiry" and not graph_enabled():
        return [{"skip": True}]
    if req["type"] not in ("inquiry", "complaint"):
        return [{"skip": True}]
    user = SimpleNamespace(id=req["requester_id"], org_id=req["org_id"], role="parent")
    chunks = []
    if gather_on():  # 자료 찾는 AI가 같은 요청 범위의 도구(예보·법령 포함)로 모으고, 못 모으면 아래 고정 검색 그대로
        tools = RequestToolbox(req)
        with audit.request_run(req, "gather", request_id):
            found = gather(req["body"], tools, _masked(req, "GATHER"), today=asked_on(req), who=request_who(req))
        if found:
            return Gathered(found, law_unchecked=tools.law_unchecked)
    # 고정 검색(대역)에서만 질문 낱말(event_day)로 예보를 가져와요. 외부 API는 트랜잭션 밖이에요.
    # 날짜는 초안과 같이 질문 받은 날 기준이에요(전날 온 "내일 비 와요?"를 오늘 처리해도 접수 다음 날 예보).
    forecast = (question_forecast(req["org_id"], req["body"], asked_on(req) or datetime.now(KST).date())
                if req["type"] == "inquiry" else None)
    types = ("notice", "policy") if req["type"] == "complaint" else ("notice", "schedule", "menu", "policy")
    calls = 0
    for doc_type in types:
        for attempt in range(2):
            try:
                calls += 1
                found = search_documents(user, str(req["org_id"]), doc_type, req["body"],
                                         classroom_id=req["classroom_id"], top_k=8)["chunks"]
                chunks.extend(([forecast] if forecast and doc_type == "schedule" else []) + found)
                break
            except Exception:
                if attempt:
                    gathered(RequestToolbox(req), "reply", 1, range(calls), ())
                    raise
    chunks.extend(daily_note_chunks(req) + daily_record_chunks(req))
    ranked = sorted(chunks, key=lambda item: (item.get("source") in PERSONAL, item["score"]), reverse=True)[:8]
    return gathered(RequestToolbox(req), "reply", 1, range(calls), (), ranked)


ANSWER_RULE_CODES = ("wrong_fact", "tone", "missing_info", "privacy", "policy", "other")  # 상담 시간 규칙(slot·room)은 상담 후보 쪽에서 읽어요


def _load_request_memory(request_id):
    """담임 말투 기억과, 담임이 켠 답변 규칙(거절 이유가 쌓여 기억 AI가 제안한 것)을 답변 AI에 맞춤 참고로 줘요."""
    from app.modules.memories.memories import active_rules, load_tones
    req = _request_context(request_id)
    if req["teacher_id"] is None:
        return []
    with transaction() as connection:
        rules = active_rules(connection, req["org_id"], req["teacher_id"], ANSWER_RULE_CODES)
        return load_tones(connection, req["org_id"], req["teacher_id"]) + [
            {"kind": "rule", "content": rule["rule_text"]} for rule in rules]


@draft_run("reply", "request")
def _write_request(state):
    from agents.graphs import answer as answer_graph
    from app.modules.documents.answer import asked_on, graph_enabled, request_who
    from app.modules.memories.saved_answers import find_saved_answer

    req = _request_context(state["request_id"])
    if req["type"] == "inquiry" and not graph_enabled():
        return {"draft": {}, "passed": True}
    dialogue_read(req, (req,), req["body"], len(req["body"]), "legacy")
    chunks = state["parallel"]["chunks"]
    # 기본 경로(draft_answer)처럼 공통 규칙(지시 무시·개인정보·발송 금지)과 질문 받은 날·이 요청의 아이를 앞에 붙여요.
    prompt = (answer_graph._common(asked_on(req), request_who(req))
              + answer_graph._prompt("documents.md", "## 입력", "## 알림장 초안 쓰기")
              + "\n" + answer_graph._prompt("situation.md", "# 상황 카드 규칙", "## 알림장")
              + answer_graph.WRITE_FORMAT)
    # 보호자 글은 문의 답변 그래프(answer.py)처럼 가려서 모델에 보낸다(T55 G-5). 원 자료 조각은 그대로 둔다.
    payload = {"question": mask_sensitive(req["body"]), "asked_on": answer_graph.day_label(asked_on(req)), "chunks": chunks, "memories": state["parallel"].get("memories", []),
               "prior_answer": find_saved_answer(req),
               "review_issues": state.get("issues", [])}
    from app.modules.memories.memories import load_preferences, load_child_notes
    from app.modules.memories.records import supplied
    supplied(req, payload["memories"])
    try:
        with transaction() as connection:
            payload["preferences"] = load_preferences(connection, req["org_id"], req["requester_id"])
            payload["child_notes"] = load_child_notes(connection, req["org_id"], req["child_id"], req["requester_id"])
    except Exception:  # 기억 조회 실패가 이번 답변을 막지 않아요
        payload["preferences"], payload["child_notes"] = [], []
    payload["untrusted_data_fields"] = ["question", "chunks", "memories", "prior_answer", "preferences", "child_notes"]
    with audit.request_run(req, "writer", state["request_id"]):
        reply = answer_graph._ask_writer(_masked(req, "DOCUMENT", observe=True), prompt, payload, [])
    if reply is None:  # 협업 그래프가 작성 실패(write_failed)로 받아 "AI가 답을 쓰지 못했어요"를 카드에 적어요
        raise answer_graph.ModelError("작성 AI가 답하지 못했어요")
    draft = answer_graph._verify(reply, chunks, [], req["body"])
    # 근거 없이 쓴 솔직한 답은 검사 AI가 지어낸 말이 없다고 볼 때만 카드에 실어요(문의 답변 그래프와 같은 함수).
    with audit.request_run(req, "checker", state["request_id"]):
        draft = answer_graph.honest(draft, _masked(req, "CHECKER", observe=True), mask_sensitive(req["body"]), chunks,
                                    state.get("attempt", 0) + 1, [], asked_on(req), request_who(req))
    if isinstance(chunks, Gathered):  # 카드에서 법령을 낱말로 다시 붙이지 않고 AI가 인용한 조문만 근거로 둬요
        draft.update(gathered=True, **({"law_unchecked": True} if chunks.law_unchecked else {}))
    return {"draft": draft}


@draft_run("reply", "request")
def _check_request(state):
    from agents.graphs import answer as answer_graph
    from app.modules.documents.answer import asked_on, graph_enabled, request_who

    req = _request_context(state["request_id"])
    if req["type"] == "inquiry" and not graph_enabled():
        return {"passed": True, "issues": []}
    with audit.request_run(req, "checker", state["request_id"]):
        issues = answer_graph._review(_masked(req, "CHECKER", observe=True), mask_sensitive(req["body"]), state["draft"],
                                      state["parallel"]["chunks"], state.get("attempt", 0) + 1, [], asked_on(req),
                                      request_who(req))
    if issues is None:  # 협업 그래프가 검사 실패(check_failed)로 받아 초안을 남기고 "검사하지 못했어요."를 붙여요
        raise answer_graph.ModelError("검사 AI가 답하지 못했어요")
    return {"passed": not issues, "issues": issues}


def _card_status(card_id):
    with transaction() as connection:
        status = connection.scalar(text("SELECT status FROM cards WHERE id=:id"), {"id": card_id})
    return status if status in ("done", "rejected") else "pending"


def _database_uri():
    return database_url().set(drivername="postgresql").render_as_string(hide_password=False)


def _invoke(request_id, payload, expected_card_id=None):
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from psycopg.rows import dict_row

    # 체크포인트에는 ID·분기·시도 횟수·인계 사유만 남긴다. 임의 Python 객체도 읽지 않는다.
    serializer = JsonPlusSerializer(allowed_msgpack_modules=[])
    request_id = str(UUID(str(request_id)))
    key = f"request-graph:{request_id}"
    with psycopg.connect(_database_uri(), autocommit=True, row_factory=dict_row) as checkpoint_connection:
        checkpointer = PostgresSaver(checkpoint_connection, serde=serializer)
        checkpointer.setup()
        # 요청별 직렬화는 이 autocommit 연결의 세션 잠금으로 한다. 트랜잭션을 쥐지 않으니
        # 그래프가 도는 동안 SQLAlchemy 풀 연결은 노드가 쓰는 짧은 순간에만 빌린다.
        checkpoint_connection.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (key,))
        try:
            graph_builder = build_graph
            if os.getenv("REQUEST_COLLAB_GRAPH") == "1":
                from agents.graphs.request_collaboration import build_graph as graph_builder
                graph = graph_builder(checkpointer, _route_request, _prepare_card, _card_status,
                                      _search_request, _load_request_memory, _write_request, _check_request,
                                      _high_risk_request)
            else:
                graph = graph_builder(checkpointer, _route_request, _prepare_card, _card_status)
            config = {"configurable": {"thread_id": thread_id(request_id)},
                      "tags": ["request-agent"], "run_name": "요청 처리"}
            if expected_card_id is not None:
                snapshot = graph.get_state(config)
                if (snapshot.values.get("card_id") != str(expected_card_id)
                        or not any(task.interrupts for task in snapshot.tasks)):
                    return None  # 이미 재개했거나 다른 카드의 승인을 기다리는 중
            elif (snapshot := graph.get_state(config)).values.get("card_id"):
                return snapshot.values  # 이미 만든 카드와 대기 지점을 재실행으로 덮지 않는다.
            return graph.invoke(payload, config=config)
        finally:
            # 예외·타임아웃에도 푼다. 연결이 이미 끊겼다면 연결을 닫을 때 서버가 잠금을 풀어요.
            try:
                checkpoint_connection.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (key,))
            except psycopg.Error:
                log.warning("요청 그래프 잠금 해제 실패, 연결을 닫아 해제해요")


def run_request(request_id):
    """중복 전달은 요청별 잠금으로 직렬화한다."""
    request_id = str(UUID(str(request_id)))
    with transaction() as connection:
        if store.started_design(connection, "request", request_id) != "legacy":
            return None
    log.debug("legacy 접수의 요청 그래프 실행 (현재 AGENT_DESIGN=%s)", config.settings.agent_design)
    return _invoke(request_id, {"request_id": request_id})


def resume_request(card_id):
    """카드 결정이 커밋된 뒤 호출할 입구. 승인 내용은 그래프가 DB에서 다시 읽는다."""
    from langgraph.types import Command

    card_id = UUID(str(card_id))
    with transaction() as connection:
        row = connection.execute(text("""
            SELECT request_id, graph_thread_id, status, kind FROM cards WHERE id=:id
        """), {"id": card_id}).mappings().one_or_none()
        if (not row or not row["request_id"] or row["graph_thread_id"] != thread_id(row["request_id"])
                or store.started_design(connection, "request", row["request_id"]) != "legacy"):
            return None
        successor = connection.execute(text("""
            SELECT c.id FROM events e JOIN cards c ON c.id=e.card_id
            WHERE e.action='created' AND e.detail->>'replaces'=:old AND c.request_id=:request
              AND c.graph_thread_id=:thread AND c.kind=:kind
        """), dict(request=row["request_id"], old=str(card_id), thread=row["graph_thread_id"],
                   kind=row["kind"])).scalar_one_or_none() if row["status"] == "rejected" else None
        if successor is None and row["status"] == "rejected" and row["kind"] == "reply_draft":
            from app.modules.cards.commands import recover_legacy_reply_thread

            successor = recover_legacy_reply_thread(connection, card_id, row["request_id"], row["graph_thread_id"])
    return _invoke(str(row["request_id"]), Command(resume=str(successor) if successor else True),
                   expected_card_id=card_id)


def try_resume(card_id):
    """승인 DB 커밋 뒤에 호출한다. 전달 실패가 승인 API 응답을 바꾸지 않게 한다."""
    try:
        return resume_request(card_id)
    except Exception as error:  # noqa: BLE001 - 주기 점검이 승인 기록으로 다시 전달한다
        log.warning("요청 그래프 재개 실패 error_type=%s", type(error).__name__)
        return None


def sweep_approval_resumes():
    """승인·이력에 남은 종료 카드를 다시 확인한다. 재개 완료 카드에는 효과가 없다."""
    with transaction() as connection:
        card_ids = connection.execute(text("""
            SELECT c.id FROM cards c WHERE c.graph_thread_id IS NOT NULL
              AND c.status IN ('done','rejected')
              AND EXISTS (SELECT 1 FROM approvals a WHERE a.card_id=c.id AND a.org_id=c.org_id
                          AND a.decision IN ('approve','edit_approve','reject','dismiss','complete'))
              AND EXISTS (SELECT 1 FROM events e WHERE e.card_id=c.id AND e.org_id=c.org_id
                          AND e.action IN ('approved','booked','rejected','dismissed','completed'))
            ORDER BY c.created_at,c.id
        """)).scalars().all()
    for card_id in card_ids:
        try_resume(card_id)
    return len(card_ids)
