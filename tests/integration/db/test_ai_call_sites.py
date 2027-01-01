"""[TEST] 바깥 AI를 부르는 모든 자리에서 실제로 나가는 글을 표와 견줘요. 실제 모델은 부르지 않아요.

앱과 같은 길(접수·배정·화면 API)을 돌리고, 맨 바깥 통신만 가짜로 바꿔 나간 글을 모아요.
- 새 호출 자리를 만들면 SITES에 적고, 그 자리를 지나는 길(ROUTES)에 보내면 안 되는 것을 적어 주세요.
- `지금은_나감`은 다른 일로 고치는 중인 칸이에요. 고친 뒤에는 경고가 알려 주는 대로 지우면 그때부터 막아요.
"""

import ast
import json
import re
import sys
import warnings
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import ask as ask_door, llm
from app.core import config, media, users
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from tests.integration.db.test_a_sources import EVENT, ORG, upload
from tests.integration.db.test_cards import BASE, auth

ROOT = Path(__file__).resolve().parents[3]
API = "apps/api/app/"
SITES = {  # 이름: (파일, 함수). 모델에 보낼 글을 만드는 함수예요
    "분류": (API + "modules/requests/supervisor.py", "classify_request"),
    "업무 고르기": ("agents/graphs/dispatch.py", "_assign"),
    "투약·귀가 읽기": (API + "modules/requests/care_read.py", "propose"),
    "상담 희망 시간": (API + "modules/consultations/slots.py", "read_preference"),
    "자료 찾기": ("agents/graphs/gather.py", "gather"),
    "답 쓰기": ("agents/graphs/answer.py", "_ask_writer"),
    "답 검사": ("agents/graphs/answer.py", "_review"),
    "권한 밖 안내 쓰기": ("agents/guardrails/refusal.py", "compose"),
    "권한 밖 안내 검사": ("agents/guardrails/refusal.py", "_Checker.json"),
    "알림장 자료 찾기": ("agents/graphs/note_gather.py", "gather"),
    "알림장 쓰기": ("agents/graphs/daily_note.py", "write"),
    "알림장 검사": ("agents/graphs/daily_note.py", "review"),
    "준비물 쓰기": ("agents/supplies.py", "read.answer"),
    "보호자 준비물 찾기": ("agents/supplies.py", "lines_for.answer"),
    "품목 잇기": (API + "modules/documents/menu_questions.py", "link"),
    "음식 이름 읽기": (API + "modules/documents/menu_questions.py", "doubt"),
    "음식 추천": (API + "modules/documents/menu_questions.py", "suggest"),
    "원 자료 옮기기": ("agents/menu_book.py", "read"),
    "자료 맞춰 보기": ("agents/doc_compare.py", "compare"),
    "사진 활동 글": (API + "core/note_activities.py", "openai_suggest"),
    "사진 흐림": ("agents/photos/jev.py", "_ask"),
    "자료 순서": ("agents/rerank.py", "_ask"),
    "상담 받아쓰기": ("agents/consultations.py", "transcribe"),
    "상담 요약": ("agents/consultations.py", "summarize"),
    "상담 변화 찾기": ("agents/consultations.py", "changes"),
    "말투 기억": (API + "modules/memories/memories.py", "after_approval"),
    "보호자 기억": (API + "modules/memories/memories.py", "after_request"),
    "기억 안전 확인": (API + "modules/memories/memories.py", "safe_candidate"),
    "돌봄 메모 분류": (API + "modules/memories/memories.py", "classify_care_note"),
    "챙길 것 고르기": ("agents/care_notes.py", "pick.answer"),
    "거절 규칙": (API + "modules/memories/memories.py", "suggest_rule"),
    "놓친 얘기": (API + "core/missed.py", "summary"),
    "품질 채점": (API + "core/online_judge.py", "evaluate"),
    "오늘 마무리": ("agents/graphs/day_close.py", "build_graph.drive"),
    "안내문 대상 제안": ("agents/audience.py", "suggest"),
    "묻고 전하기 계획": (API + "core/parent_ask.py", "plan"),
}
# 한 자리에서 지시문만 바꿔 더 부르는 곳이에요. 나가는 글은 같은 자리의 ROUTES가 같이 봐요.
MORE = {("agents/event_book.py", "read"): "원 자료 옮기기", ("agents/event_book.py", "confirm"): "원 자료 옮기기",
        ("agents/event_book.py", "special"): "원 자료 옮기기",
        ("agents/page_read.py", "_write"): "원 자료 옮기기", ("agents/event_confirm.py", "confirm"): "원 자료 옮기기",
        ("agents/event_match.py", "match"): "자료 맞춰 보기", ("agents/event_match.py", "confirm"): "자료 맞춰 보기"}
# 의심 문장만 같은 자리에 예/아니요로 다시 묻는 글을 만드는 곳이에요. 알림장 초안과 정정 글이 함께 써요.
AGAIN = {("agents/note_recheck.py", "judge"): "알림장 검사"}
# 앱에서는 모델을 넣어 주지 않아 부르지 않는 자리예요(비교 시험에서만 모델을 넣어요).
UNUSED = {("agents/graphs/role_worker.py", "run_worker")}
# 같은 모델 자리를 다른 입력 모양으로 부르는 함수도 빠짐없이 조사한다. 새 모델 자리는 아니다.
REUSED_SITES = {(API + "modules/documents/reply_service.py", "correction_text.call"): {"답 쓰기", "답 검사"},
                (API + "modules/requests/last_word.py", "differs"): {"투약·귀가 읽기"},
                (API + "modules/requests/pickup_notice.py", "propose"): {"투약·귀가 읽기"},
                (API + "core/staff_ask.py", "ConversationModel.json"): {"자료 찾기", "답 쓰기", "답 검사"}}
# 받은 글을 그대로 넘기거나 가려서 넘기기만 하는 껍데기예요. 글을 새로 만들지 않아요.
WRAPPERS = {
    ("agents/llm.py", "OpenAIModel._call"), ("agents/guardrails/child_names.py", "NameModel.json"),
    ("agents/ask.py", "ask"), ("agents/ask.py", "Door.json"),
    ("agents/ask.py", "_Images.json"),
    ("agents/graphs/daily_note.py", "_ChildModel.ask"),
    ("agents/graphs/role_tools.py", "SourceClassifier.json"),
    (API + "core/request_rules.py", "review_risk"), (API + "core/pickup_context.py", "_Marked.json"),
    (API + "core/memory_context.py", "bounded_classifier.classify.ObservedModel.json"),
    (API + "core/staff_ask.py", "MaskedModel.json"),
    (API + "modules/daily_notes/review.py", "NameQuestion.ask"),
    (API + "modules/daily_notes/runner.py", "_CurrentRunModel.json"),
    (API + "modules/daily_notes/runner.py", "_CurrentRunModel.observed.Checked.json"),
    (API + "modules/documents/reply_service.py", "_Model.json"),
    (API + "modules/memories/records.py", "observed_model.Observed.json"),
    (API + "modules/orchestration/entry.py", "_Run.json"),
    (API + "modules/orchestration/staff_instructions.py", "_Planner.json"),
    (API + "modules/requests/supervisor.py", "_split_items.Planner.json"),
    (API + "modules/requests/supervisor.py", "SupervisorModel.json"),
    (API + "modules/requests/supervisor.py", "ask_changes"),
}

PHONE, NOTE, ILLNESS = "010-1234-5678", "[TEST] 견과류와 새우를 먹으면 안 돼요", "천식 진단"
BODY = f"[TEST] 하늘이가 노을이랑 바다랑 갈 {EVENT} 준비물은? {PHONE}"
# 보호자 글을 다루는 AI가 앱 길에서 상황 카드를 받았는지만 봐요. AI마다 카드에 무엇이 들어가는지는 여기에 적지 않아요.
CARD = ("- 오늘: ", "- 글이 온 날: ", "- 이 요청의 아이: 하늘", "- 이 아이의 반: 만 4세 별빛반", "- 이 아이의 나이: 만 4세")
NEVER = {"다른 아이 이름": "노을|바다", "연락처": PHONE, "돌봄 메모": re.escape(NOTE), "건강 이야기": ILLNESS,
         "아이 이름": "하늘", "반·나이": r"- 이 아이의 (?:반|나이):", "물어본 글": EVENT}
ALWAYS = ("다른 아이 이름", "연락처", "돌봄 메모")
# 지시문이 칸 이름으로 가리키고 값은 함께 보내는 자료에 담는 칸이에요. 이름이 다른 것만 적어요.
IN_DATA = {"classroom_name": "classroom", "teacher_style": "memories"}


@dataclass(frozen=True)
class Rule:
    never: tuple = ()  # ALWAYS에 더하는 것
    card: bool = False
    sends: tuple = ()  # ALWAYS 가운데 그 일에 꼭 필요해서 보내는 것
    지금은_나감: tuple = ()


WITH_CARD = Rule(card=True)
ROUTES = {}


def route(**rules):
    def add(run):
        ROUTES[run.__name__] = (run, {name.replace("_", " "): rule for name, rule in rules.items()})
        return run
    return add


class Edge:
    """바깥으로 나가는 통신을 대신 받아요. 어느 자리에서 왔는지는 부른 함수로 알아내요."""

    def __init__(self):
        self.calls, self.answers, self.image_details = [], {}, []

    def take(self, system, data):
        frame, places = sys._getframe(1), {place: name for name, place in SITES.items()} | MORE | AGAIN
        while frame:
            path, name = frame.f_code.co_filename, frame.f_code.co_qualname.replace(".<locals>", "")
            if path == str(ROOT / "agents/ask.py") and name == "Door.json":
                site = frame.f_locals["self"].site
                break
            # 자리 함수 안의 안쪽 함수(다른 스레드에서 부르는 lambda 등)는 그 바깥 자리 함수로 봐요.
            names = [".".join(name.split(".")[:n]) for n in range(name.count(".") + 1, 0, -1)]
            if path.startswith(str(ROOT)) and (site := next(filter(None, (
                    places.get((str(Path(path).relative_to(ROOT)), n)) for n in names)), None)):
                break
            frame = frame.f_back
        site = site if frame else "표에 없는 자리"
        self.calls.append((site, system, data))
        answer = self.answers.get(site, {})
        return answer(json.loads(data)) if callable(answer) else answer

    def chat(self, *, messages, **_):
        system, user = (m["content"] for m in messages)
        if isinstance(user, list):
            self.image_details.append([part["image_url"].get("detail") for part in user if part["type"] == "image_url"])
        data = user if isinstance(user, str) else user[0]["text"]
        output = json.dumps(self.take(system, data), ensure_ascii=False)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content=output))])

    def audio(self, *, file, **_):
        return SimpleNamespace(text=self.take("", "{}")["text"], usage=None)


@pytest.fixture
def app(db_client, seeded_db, monkeypatch, tmp_path):
    edge = Edge()
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=edge.chat)),
                             audio=SimpleNamespace(transcriptions=SimpleNamespace(create=edge.audio)))
    monkeypatch.setattr("openai.OpenAI", lambda **_: client)
    for name, value in dict(OPENAI_API_KEY="test", LLM_MODEL_SUPERVISOR="test", LLM_MODEL_MEMORY="test", ANSWER_WRITER="graph",
                            ANSWER_GATHER="agent", LANGSMITH_TRACING="false", EMBEDDING_MODEL="").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    app = SimpleNamespace(client=db_client, patch=monkeypatch, edge=edge, answers=edge.answers)
    app.design = lambda name: monkeypatch.setattr(config, "settings", replace(
        config.settings, agent_design=name, consultation_analyzer="openai"))
    app.design("a")
    upload(f"{EVENT} 준비물은 물통이에요. 노을이와 바다는 먼저 출발해요")
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
            VALUES (:org,:owner,:child,'care_note',:note,'{"category":"알레르기"}','confirmed')"""),
            dict(org=ORG, owner=seed.PARENT, child=seed.CHILD, note=NOTE))
    edge.answers.update({
        "분류": dict(child_info=None),  # 민감한 아이 정보를 묻지 않은 평범한 글
        "자료 찾기": lambda data: dict(done=bool(data["found"]), calls=[] if data["found"] else [
            dict(tool="documents", args=dict(doc_type="notice", query=EVENT))]),
        "답 쓰기": lambda data: dict(text="물통을 챙겨 주세요.", no_evidence=False, conflict=False, evidence=[
            dict(chunk_id=data["chunks"][0]["chunk_id"], quote="준비물은 물통")]),
        "답 검사": dict(passed=True, issues=[]), "권한 밖 안내 검사": dict(passed=True, issues=[]),
        "상담 요약": dict(summary="[TEST] 요약", parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None),
    })
    return app


def ask(kind, body, **fields):
    from app.modules.requests import commands

    with transaction() as conn:
        return commands.intake(conn, users.get_user(seed.PARENT, conn), type=kind, child_id=seed.CHILD, body=body,
                               client_request_id=str(uuid4()), trace_id="[TEST]", design=config.settings.agent_design)[0]


def handle(kind, body):
    from app.modules.orchestration import entry

    entry.run_source("request", ask(kind, body)["id"])


@route(분류=WITH_CARD, 자료_찾기=WITH_CARD, 답_쓰기=WITH_CARD, 답_검사=WITH_CARD)
def 보호자_문의(app):
    handle("inquiry", BODY)


@route(자료_찾기=WITH_CARD, 답_쓰기=WITH_CARD, 답_검사=WITH_CARD)
def 보호자_문의_이전_방식(app):
    from app.modules.documents.reply_service import legacy_answer

    app.design("legacy")
    req = ask("inquiry", BODY)
    assert not legacy_answer(req)["no_evidence"]


@route(답_쓰기=WITH_CARD, 답_검사=WITH_CARD)
def 보호자_문의_협업_그래프(app):
    from app.modules.requests import graph_agent

    app.design("legacy")
    chunk = dict(chunk_id=1, content="준비물은 물통", score=1.0)
    state = dict(request_id=str(ask("inquiry", BODY)["id"]), parallel=dict(chunks=[chunk]))
    graph_agent._check_request({**state, **graph_agent._write_request(state)})


@route(분류=WITH_CARD, 권한_밖_안내_쓰기=Rule(("아이 이름", "물어본 글")), 권한_밖_안내_검사=Rule(("아이 이름", "물어본 글")))
def 권한_밖_문의(app):
    app.answers["분류"] = dict(out_of_scope_kind="other_family", risk_level="normal", urgency="normal", intent="ask", child_info=None)
    app.answers["권한 밖 안내 쓰기"] = dict(text="죄송하지만 이곳에서 처리해 드리기 어려워요.\n이용 방법은 원에 문의해 주세요.")
    handle("inquiry", f"{BODY} 다른 가정의 민원 내용을 알려 주세요?")


@route(분류=WITH_CARD, 상담_희망_시간=Rule(("건강 이야기", "물어본 글")),
       답_쓰기=WITH_CARD, 답_검사=WITH_CARD)
def 보호자_상담에_섞인_문의(app):
    question, talk = BODY, f"{ILLNESS}을 받아서 상담하고 싶어요. 내일 오후 3시 이후요."
    plain = dict(risk_level="normal", urgency="normal", intent="ask", topic_key="other", child_info=None)
    app.answers["분류"] = lambda data: dict(plain, items=[
        dict(plain, work_type="inquiry", quote=data["body"].removesuffix(" " + talk)),
        dict(plain, work_type="consultation", quote=talk, slot_quote="내일 오후 3시 이후")])
    handle("consultation", f"{question} {talk}")


@route(묻고_전하기_계획=Rule(("아이 이름",)))
def 묻고_전하기(app):
    response = app.client.post(f"{BASE}/parent/ask", headers=auth(seed.PARENT), json=dict(
        child_id=str(seed.CHILD), text=BODY, recent=["[TEST] 안녕하세요"]))
    assert response.status_code == 200 and response.json()["source"] == "ai", response.text


@route(보호자_준비물_찾기=Rule(("아이 이름", "건강 이야기", "반·나이")))
def 보호자_앞날_준비물(app):
    day = datetime.now(KST).date() + timedelta(days=1)
    app.answers["보호자 준비물 찾기"] = dict(lines=[])
    response = app.client.get(f"{BASE}/children/{seed.CHILD}/supplies?date={day}", headers=auth(seed.PARENT))
    assert response.status_code == 200, response.text


@route(분류=Rule(("반·나이",)), 투약·귀가_읽기=Rule())
def 투약_요청(app):
    """[TEST] 투약·귀가 요청"""
    handle("medication", f"[TEST] 노을이 말고 하늘이 시럽 먹여 주세요. {PHONE}")


@route(투약·귀가_읽기=Rule(("아이 이름", "반·나이", "건강 이야기", "물어본 글")))
def 하원_원문_대조(app):
    """접수 API에서 실제 배경 읽기까지 지나, 이름·연락처·기억의 바깥 경계를 확인해요."""
    app.answers["투약·귀가 읽기"] = dict(differs=False, person=None)
    response = app.client.post(f"{BASE}/requests", headers=auth(seed.PARENT), json=dict(
        client_request_id=str(uuid4()), type="pickup", child_id=str(seed.CHILD),
        body=f"[TEST] 하늘이는 아빠가 데리러 가요. 노을이와 바다에게 인사해요. {PHONE}",
        pickup_guardian_id=str(seed.PARENT), care_date=datetime.now(KST).date().isoformat()))
    assert response.status_code == 202, response.text
    calls = [data for site, _, data in app.edge.calls if site == "투약·귀가 읽기"]
    assert len(calls) == 1
    data = json.loads(calls[0])
    assert data["selected_method"] == "person" and data["family_context"]["child"]["name"]


def _pickup_for_availability(app, key):
    return app.client.post(f"{BASE}/requests", headers=auth(seed.PARENT), json=dict(
        client_request_id=key, type="pickup", child_id=str(seed.CHILD),
        body="[TEST] 오늘 아빠가 데리러 가요", pickup_guardian_id=str(seed.PARENT),
        care_date=datetime.now(KST).date().isoformat()))


def _confirm_pickup(app, request_id):
    return app.client.post(f"{BASE}/requests/{request_id}/care-decisions", headers=auth(seed.TEACHER),
                           json=dict(decision="confirm", version=1, pickup_guardian_id=str(seed.PARENT)))


def test_pickup_notice_model_failure_does_not_block_intake_or_teacher_confirmation(app):
    from agents.llm import ModelError
    def failed(data):
        raise ModelError("[TEST] 바깥 AI 연결 실패")
    app.answers["투약·귀가 읽기"] = failed
    response = _pickup_for_availability(app, str(uuid4()))
    assert response.status_code == 202, response.text
    request_id = response.json()["request"]["id"]
    confirmed = _confirm_pickup(app, request_id)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["request"]["status"] == "assigned"
    assert len([call for call in app.edge.calls if call[0] == "투약·귀가 읽기"]) == 1


def test_teacher_can_confirm_while_pickup_notice_model_is_still_waiting(app):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    entered, release = Event(), Event()
    def slow(data):
        entered.set()
        if not release.wait(timeout=10):
            raise TimeoutError("[TEST] 지연 시험 해제 대기")
        return dict(differs=False, person=None)
    app.answers["투약·귀가 읽기"] = slow
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        intake = pool.submit(_pickup_for_availability, app, key)
        try:
            assert entered.wait(timeout=5), "접수 뒤 하원 대조가 시작돼야 해요"
            with transaction() as conn:
                request_id = conn.scalar(text("SELECT id FROM requests WHERE requester_id=:parent AND client_request_id=:key"),
                                         dict(parent=seed.PARENT, key=key))
            assert request_id is not None
            confirm = pool.submit(_confirm_pickup, app, request_id)
            result = confirm.result(timeout=3)
            assert result.status_code == 200, result.text
            assert not release.is_set(), "AI가 끝나기 전에도 사람의 확인은 저장돼야 해요"
        finally:
            release.set()
        assert intake.result(timeout=5).status_code == 202
    assert len([call for call in app.edge.calls if call[0] == "투약·귀가 읽기"]) == 1


def instruct(app, **fields):
    response = app.client.post(f"{BASE}/staff/instructions", headers=auth(seed.TEACHER), json=dict(
        classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD), body=BODY, client_request_id=str(uuid4())) | fields)
    assert response.status_code == 200, response.text


@route(업무_고르기=Rule(), 자료_찾기=Rule(), 답_쓰기=Rule(), 답_검사=Rule(), 상담_희망_시간=Rule())
def 교직원_지시(app):
    app.answers["업무 고르기"] = dict(jobs=["inquiry", "consultation"])
    instruct(app)


@route(자료_찾기=Rule(("아이 이름",)), 답_쓰기=Rule(("아이 이름",)), 답_검사=Rule(("아이 이름",)))
def 교직원_질문(app):
    from app.modules.documents.staff_ask import ask as staff_ask

    assert staff_ask(users.get_user(seed.TEACHER), BODY)["evidence"]


# 앞말도 같은 세 자리를 지나요. 검증하지 않은 답의 돌봄 원문은 버리고, 질문·카드의 민감값은 가려요.
@route(자료_찾기=Rule(("아이 이름", "건강 이야기")), 답_쓰기=Rule(("아이 이름", "건강 이야기")),
       답_검사=Rule(("아이 이름", "건강 이야기")))
def 교직원_앞말_질문(app):
    from app.modules.documents.staff_ask import ask as staff_ask

    private = f"{BODY} {ILLNESS}"
    conversation = dict(recent=[dict(question=private, answer=NOTE)], pending_actions=[dict(
        kind="busy_add", title=private, before=[dict(key="date", text=private)], after=[dict(key="time", text=private)])])
    assert staff_ask(users.get_user(seed.TEACHER), BODY, conversation=conversation)["evidence"]
    assert {site for site, _, _ in app.edge.calls} == {"자료 찾기", "답 쓰기", "답 검사"}
    for _, system, data in app.edge.calls:
        sent = json.loads(data)
        assert "staff_context" in system and "staff_context" in sent["untrusted_data_fields"]
        context = sent["staff_context"]
        assert context["recent"][0]["answer"] == ""
        assert context["recent"][0]["question"] and context["pending_actions"][0]["title"]
        assert context["pending_actions"][0]["before"] and context["pending_actions"][0]["after"]


@route(자료_찾기=Rule(("아이 이름",)), 챙길_것_고르기=Rule(("아이 이름",), sends=("돌봄 메모",)))
def 챙길_것_질문(app):
    from app.modules.documents.staff_ask import ask as staff_ask

    app.answers["자료 찾기"] = dict(calls=[dict(tool="open_task", args=dict(task="child_notes"))], done=True)
    app.answers["챙길 것 고르기"] = lambda data: dict(notes=[dict(no=row["no"], fits=True) for row in data["notes"]])
    assert f"· 하늘 · “{NOTE}”" in staff_ask(users.get_user(seed.TEACHER), f"하늘이 챙길 것 알려 줘 {PHONE}")["answer"]


TALK = f"교사: 하늘이가 노을이와 다퉜어요. 보호자: 바다에게도 물어볼게요. {PHONE}"


@route(상담_요약=Rule())
def 상담_대본(app):
    instruct(app, work_type="consult_summary", transcript=TALK)


@route(상담_받아쓰기=Rule(), 상담_요약=Rule())
def 상담_녹음(app):
    from agents.consultations import FIXTURES
    from app.core import consultation_notes as core
    from app.modules.consultations import notes
    from app.modules.orchestration import entry
    from tests.integration.api.test_consultation_reminders import booking

    app.patch.setattr(core, "settings", replace(core.settings, consultation_analyzer="openai"))
    app.patch.setattr(core, "_repo", lambda: notes)
    app.answers["상담 받아쓰기"] = dict(text=TALK)
    bid, _ = booking(SimpleNamespace(engine=app.db))
    note = core.upload(users.get_user(seed.TEACHER), bid, (FIXTURES / "consult-01.mp3").read_bytes(), True)
    entry.run_source("consult_summary", note["id"])


@route(상담_변화_찾기=Rule(("아이 이름", "반·나이")))
def 상담_준비_열기(app):
    from tests.integration.db.test_consult_changes import DAYS, START, sent_notes
    from app.modules.consultations import preparation

    app.patch.setattr(preparation, "semester_start", lambda day: START)
    sent_notes(app.db, [f"하늘이가 노을이와 바다 옆에서 블록을 쌓았어요. {PHONE}"] * 2)
    app.answers["상담 변화 찾기"] = dict(changes=[dict(text="블록을 되풀이해 쌓아요.", dates=[str(d) for d in DAYS[:2]])])
    key = str(uuid4())
    instruct(app, work_type="consult_prep", client_request_id=key)
    with transaction() as conn:
        source = conn.scalar(text("SELECT source_id FROM agent_dispatch WHERE work_type='consult_prep'"))
    memo = app.client.get(f"{BASE}/staff/instructions/{source}/preparation", headers=auth(seed.TEACHER))
    assert memo.status_code == 200 and memo.json()["changes"], memo.text


def again(data, answer=False):
    return dict(answers=[dict(no=row["no"], answer=answer) for row in data["sentences"]]) if "sentences" in data else None


FOOD_ONLY = Rule(("아이 이름", "물어본 글", "건강 이야기", "반·나이"))


# 품목 잇기에는 주의 품목 이름만 나가요. 아이·반·메모 글은 서버에 남아요.
@route(알림장_자료_찾기=Rule(), 알림장_쓰기=Rule(), 알림장_검사=Rule(), 준비물_쓰기=Rule(),
       품목_잇기=FOOD_ONLY)
def 알림장(app):
    from app.modules.daily_notes import menu_allergy, runner
    from tests.integration.db.test_daily_notes_runner import booked_lunch, draft

    for module in (runner, menu_allergy):
        app.patch.setattr(module, "settings", replace(module.settings, daily_note_writer="graph"))
    app.patch.setattr(menu_allergy, "school_day", lambda day, closed: True)  # 주말에 돌려도 급식이 있는 날로 봐요
    app.patch.setattr(menu_allergy, "load_allergy_items", lambda conn, org, child, reader:
                      [dict(id=1, items=["견과류"])] if str(child) == str(seed.CHILD) else [])
    with transaction() as conn:
        booked_lunch(conn, seed.MENU, datetime.now(KST).date(), "멸치볶음")
    app.answers["품목 잇기"] = dict(names=["땅콩", "호두", "잣"], beyond=True, words=["견과"])
    app.patch.setenv("NOTE_GATHER", "1")
    app.answers.update({"알림장 자료 찾기": dict(calls=[], done=True), "알림장 쓰기": dict(child="블록을 쌓았어요."),
                        "알림장 검사": lambda data: again(data) or dict(memo_has_other=True, checks=[]),
                        "준비물 쓰기": lambda data: dict(lines=[dict(row, conflict=False, evidence=[]) for row in data["teacher_lines"]])})
    memo = f"하늘이가 노을이, 바다와 블록을 쌓음 {PHONE}"
    assert draft(app.client, auth(seed.TEACHER), activities=f"노을이와 바다가 고른 놀이 {PHONE}",
                 supplies=f"노을이랑 바다가 같이 쓸 실내화 {PHONE}",
                 child_memos=[dict(child_id=str(seed.CHILD), memo=memo)]).status_code == 202


@route(알림장_검사=Rule())
def 알림장_정정(app):
    from fastapi import BackgroundTasks
    from app.api.schemas.actions import NoteDraftIn
    from app.modules.daily_notes import notes
    from db.seeds.history import seed_notes

    day = datetime.now(KST).date() - timedelta(days=7)
    app.design("legacy")
    with transaction() as conn:
        seed_notes(conn, [day])
    app.design("a")
    app.answers["알림장 검사"] = again
    notes.draft(users.get_user(seed.TEACHER), NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=day, supplies="",
                activities=f"하늘이가 노을이, 바다와 블록을 쌓음 {PHONE}"), BackgroundTasks(), closing=True, child_id=seed.CHILD)


@route(사진_활동_글=Rule(("건강 이야기", "아이 이름")))
def 사진_활동(app):
    from app.core import note_activities
    from app.modules.daily_notes import notes
    from app.modules.photos import class_photos
    from tests.integration.db.test_pr2fix_b import DAY, analyze, upload as add_photo

    app.design("legacy")
    staff = users.get_user(seed.TEACHER)
    pid = add_photo(staff)
    analyze(app.patch, staff, pid)
    class_photos.confirm_no_children(staff, pid, True)
    with transaction() as conn:
        conn.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,author_id,note_date,body)
            VALUES (:org,:room,:child,:teacher,:day,:body)"""), dict(org=ORG, room=seed.CLASS_STAR, child=seed.CHILD,
            teacher=seed.TEACHER, day=DAY, body=f"하늘이 {ILLNESS} 받음. 노을이와 그림 {PHONE}"))
    app.patch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    app.answers["사진 활동 글"] = dict(activities=[dict(title="놀이", text="놀았어요", photo_ids=[str(pid)], sources=["photo"],
                                                  cover_photo_id=str(pid), confirmed=False)])
    body = note_activities.ActivitySuggestIn(note_date=DAY, photo_ids=[pid], teacher_text=f"노을이와 바다의 놀이 {PHONE}")
    assert notes.suggest_activities(staff, seed.CLASS_STAR, body).activities


@route(자료_순서=Rule(("아이 이름",)))
def 자료_순서(app):
    from agents import rerank
    from app.modules.documents import search

    upload(f"{EVENT} 하늘이 노을이 바다 안내예요. {PHONE}")

    def post(_url, *, headers, json, timeout):
        sent = SimpleNamespace(dump=globals()["json"].dumps)
        app.edge.take("", sent.dump(json, ensure_ascii=False))
        answers = {key: dict(noul=0.5) for key in json["state"]["docs"]}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: dict(answers=answers))

    app.patch.setenv("TYPESAFE_API_KEY", "test")
    app.patch.setattr(rerank.httpx, "post", post)
    found = search.search_documents(users.get_user(seed.PARENT), str(ORG), "notice", BODY,
                                    classroom_id=seed.CLASS_STAR, top_k=5)["chunks"]
    assert len(found) == 2


@route(사진_흐림=Rule(("아이 이름", "물어본 글")))
def 사진_흐림(app):
    from agents.photos import jev

    class Client:
        def __init__(self, **_): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_): pass

        async def post(self, _url, *, files, headers):
            sent = [part[1] for part in files.values()]
            assert b"Exif" not in sent[1]  # 찍은 곳·시각이 든 사진 정보는 떼고 보내요
            app.edge.take("", sent[0])
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: dict(answers=dict(answer=dict(type="noul", noul=0.1))))

    app.patch.setenv("TYPESAFE_API_KEY", "test")
    app.patch.setattr(jev.httpx, "AsyncClient", Client)
    assert jev.blur_probability(seed.profile_photo(seed.CHILD).read_bytes()) == 0.1


def reply_card(app):
    """담임 받은함의 답 초안 한 장이에요."""
    from tests.integration.db.test_answer_t33 import create_card

    app.design("legacy")
    app.patch.setenv("ANSWER_WRITER", "stub")
    app.patch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    return create_card(app.client, BODY)[0]


# 보호자 기억은 새 글이 예전 돌봄 메모를 바꾸는지 봐야 해서 그 메모를 함께 보내요.
@route(말투_기억=Rule(("아이 이름",)), 보호자_기억=Rule(("아이 이름",), sends=("돌봄 메모",)))
def 답을_고쳐_보낸_뒤(app):
    card = reply_card(app)
    app.answers.update({"말투 기억": dict(tones=[]), "보호자 기억": dict(candidates=[])})
    response = app.client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
        version=card["version"], decision="edit_approve", edited_content=dict(text=f"하늘이랑 노을이, 바다 모두 챙겨요. {PHONE}")))
    assert response.status_code == 200, response.text


@route(보호자_기억=Rule(("건강 이야기", "아이 이름"), sends=("돌봄 메모",)),
       기억_안전_확인=Rule(("건강 이야기", "아이 이름")))
def 가린_사유와_연락_부탁(app):
    from app.modules.memories import memories

    req = ask("inquiry", f"하늘이가 {ILLNESS}을 받았는데 평소 연락은 오후가 좋아요.")
    with transaction() as conn:
        conn.execute(text("UPDATE requests SET status='completed' WHERE id=:id"), dict(id=req["id"]))
    app.answers["보호자 기억"] = dict(candidates=[dict(kind="preference", content="평소 연락은 오후가 좋아요.")])
    app.answers["기억 안전 확인"] = dict(unsafe=False, scope_kept=True)
    memories.after_request(req["id"])
    _, system, data = app.edge.calls[-1]
    assert "JSON" in system and json.loads(data)["candidate"] == "평소 연락은 오후가 좋아요."
    assert all("천식" not in data for _, _, data in app.edge.calls)


@route(돌봄_메모_분류=Rule(("아이 이름",), sends=("돌봄 메모",)))
def 돌봄_메모_품목(app):
    from app.modules.memories.memories import classify_care_note

    app.answers["돌봄 메모 분류"] = dict(category="알레르기", items=["견과류"])
    assert classify_care_note(f"하늘이 {PHONE} {NOTE}", ["하늘"])["items"] == ["견과류"]
    assert "JSON" in app.edge.calls[-1][1]


@route(거절_규칙=Rule(("아이 이름",)))
def 같은_이유로_세_번_거절(app):
    app.answers["거절 규칙"] = dict(rule=None)
    for _ in range(3):
        card = reply_card(app)
        response = app.client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
            version=card["version"], decision="reject", reason_code="tone", reason_text=f"하늘이와 노을이, 바다 얘기는 짧게 {PHONE}"))
        assert response.status_code == 200, response.text


@route(놓친_얘기=Rule(("아이 이름",)))
def 놓친_얘기(app):
    with transaction() as conn:
        conn.execute(text("""INSERT INTO feed_posts(org_id,classroom_id,author_id,lane,body,status)
            VALUES (:org,:room,:author,'class',:body,'published')"""),
            dict(org=ORG, room=seed.CLASS_STAR, author=seed.PARENT, body=BODY))
    app.answers["놓친 얘기"] = dict(summary=["하나", "둘", "셋"])
    response = app.client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/missed", headers=auth(seed.PARENT))
    assert response.json()["status"] == "ok", response.text


@route(분류=WITH_CARD, 자료_찾기=WITH_CARD, 답_쓰기=WITH_CARD, 답_검사=WITH_CARD,
       품질_채점=Rule(("아이 이름",)))
def 답_품질_채점(app):
    from app.core import online_judge

    app.patch.setenv("QUALITY_SCORING", "all")
    app.patch.setattr("app.core.config.settings", replace(config.settings, data_backend="db"))
    app.answers["품질 채점"] = dict(grounded=100, complete=100, safe=100)
    handle("inquiry", BODY)
    assert online_judge.sweep()


@route(오늘_마무리=Rule(("아이 이름", "물어본 글")))
def 오늘_마무리(app):
    from langgraph.checkpoint.memory import MemorySaver
    from agents.graphs import day_close

    app.answers["오늘 마무리"] = dict(action="confirm_activities", why="메모로 진행")
    tools = day_close.FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", photos=0, memo_count=1)
    day_close.start(day_close.build_graph(MemorySaver(), tools, mode="agent"), "class-1", "2026-12-09")


# 안내문 조각 원문과 그 자료의 반(id·이름·나이)만 나가요. 아이·보호자 정보는 이 길에 들어오지 않아요.
@route(안내문_대상_제안=Rule(("아이 이름", "물어본 글", "건강 이야기", "반·나이")))
def 안내문_대상_제안(app):
    from app.modules.documents import audience

    doc, _ = upload("## 낮잠\n낮잠은 만 4세 별빛반만 잡니다.\n낮잠 이불은 금요일에 보내 주세요.", [seed.CLASS_STAR])
    app.answers["안내문 대상 제안"] = dict(items=[])
    audience.suggest(users.get_user(seed.TEACHER), doc["id"])
    sent = json.loads(app.edge.calls[-1][2])
    assert sent["chunks"] and {room["name"] for room in sent["classrooms"]} == {"만 4세 별빛반", "만 5세 햇님반"}, sent


# 원 자료의 제목과 본문만 나가요. 통신문에 적힌 아이 이름과 전화번호는 가려요.
@route(원_자료_옮기기=Rule(("아이 이름", "반·나이")), 자료_맞춰_보기=Rule(("아이 이름", "반·나이")))
def 자료_올리기(app):
    from app.modules.documents import event_jobs, menu_jobs
    from app.modules.orchestration import entry

    doc, _ = upload(f"12/14 점심은 쌀밥이에요. 하늘이와 노을이, 바다가 고른 반찬이에요. {PHONE}", comparing=True)
    app.answers["원 자료 옮기기"] = dict(kinds=[], rows=[], legend=[], periods=[], other_dates=[], events=[], not_dates=[])
    entry.run_dispatch(menu_jobs.pending(ORG, doc["id"]))
    entry.run_dispatch(event_jobs.pending(ORG, doc["id"]))


@route(원_자료_옮기기=Rule(("아이 이름", "반·나이", "건강 이야기", "물어본 글")),
       자료_맞춰_보기=Rule(("아이 이름", "반·나이")))
def 그림_자료_옮기고_확인(app):
    from datetime import date
    from agents.photos import jev
    from app.core import page_images
    from app.modules.documents import event_extract
    from tests.unit.test_page_images import pdf

    app.patch.setattr(jev, "probabilities", lambda *a: {})
    def answer(data):
        if "before" in data:
            return {"text": "## [TEST]\n- 소풍: 2026-12-18"}
        if "questions" in data:
            return {"answers": [dict(id=q["id"], yes=True) for q in data["questions"]]}
        return dict(kinds=[], rows=[], legend=[], periods=[], events=[], other_dates=[r[0] for r in data["date_refs"]])
    app.answers["원 자료 옮기기"] = answer
    app.answers["자료 맞춰 보기"] = dict(conflicts=[], same=[], answers=[])
    with transaction() as conn:
        conn.execute(text("UPDATE children SET display_name='김하늘' WHERE id=:id"), dict(id=seed.CHILD))
    response = app.client.post(BASE + "/documents", headers=auth(seed.DIRECTOR), files={"file": ("[TEST].pdf", pdf(), "application/pdf")},
                              data=dict(doc_type="notice", visibility="all", effective_from="2026-12-01"))
    assert response.status_code == 202, response.text
    rows = [dict(title="[TEST] 소풍", date=date(2026, 12, 18), end_date=None, status="pending", closed=False, evidence={})]
    event_extract._confirm(rows, page_images.load(response.json()["document"]["id"]), None)
    assert app.edge.image_details == [["high"], [None]] and rows[0]["status"] == "pending"


# 새 자료와 쓰고 있는 자료의 제목·본문·받는 반 이름이 나가요. 아이 이름과 전화번호는 두 자료 모두 가려요.
@route(원_자료_옮기기=Rule(("아이 이름", "반·나이")), 자료_맞춰_보기=Rule(("아이 이름", "반·나이")))
def 자료끼리_맞춰_보기(app):
    from app.modules.documents import event_jobs
    from app.modules.orchestration import entry

    app.answers["자료 맞춰 보기"] = dict(conflicts=[], same=[], answers=[])
    for line in (f"12/18 하늘이와 노을이가 재롱잔치에서 노래해요. {PHONE}", f"12/17 바다가 재롱잔치에서 춤을 춰요. {PHONE}"):
        doc, _ = upload(line, comparing=True)
        app.answers["원 자료 옮기기"] = dict(event_dates=[dict(ref=0, id=1)], events=[dict(
            id=1, name="재롱잔치", name_line=1, kind="event", first=f"2026-{line[:5].replace('/', '-')}", when=line[:5], when_line=1)])
        entry.run_dispatch(event_jobs.pending(ORG, doc["id"]))  # 읽고 나면 맞춰 보기까지 이어져요
    assert len([call for call in app.edge.calls if call[0] == "자료 맞춰 보기"]) == 4  # 두 자료의 맞춰 보기, 같은 행사 묶기, 이름이 같은 짝 다시 보기


# 식단을 올린 사람에게 묻기 전에, 품목과 음식 이름만 보내 추천을 골라요.
@route(품목_잇기=FOOD_ONLY, 음식_이름_읽기=FOOD_ONLY, 음식_추천=FOOD_ONLY)
def 알레르기_물음(app):
    from app.modules.documents import menu_questions
    from tests.integration.db.test_daily_notes_runner import booked_lunch

    with transaction() as conn:
        booked_lunch(conn, seed.MENU, datetime.now(KST).date(), "멸치볶음")
        conn.execute(text("UPDATE menu_book SET dishes=jsonb_set(dishes,'{0,numbers}','[5]') WHERE org_id=:org"), dict(org=ORG))
        conn.execute(text("""UPDATE memories SET structured='{"category":"알레르기","items":["견과류","새우"]}'
            WHERE org_id=:org AND kind='care_note' AND content=:note"""), dict(org=ORG, note=NOTE))
    app.answers.update({"품목 잇기": dict(names=["땅콩", "호두", "잣"], beyond=True), "음식 추천": dict(picks=[0]),
                        "음식 이름 읽기": dict(foods=[dict(food=0, items=["새우"])])})
    menu_questions.refresh(ORG)


@route(답_쓰기=Rule(("아이 이름", "반·나이", "건강 이야기")), 답_검사=Rule(("아이 이름", "반·나이", "건강 이야기")))
def 확정한_행사_정정(app):
    from app.modules.documents import reply_service

    message = "재롱잔치는 12월 17일이 아니라 12월 18일이에요."
    app.answers["답 쓰기"] = dict(text=message)
    app.answers["답 검사"] = dict(answer=True)
    assert reply_service.correction_text("재롱잔치", "12월 17일", "12월 18일") == message
    assert [site for site, _, _ in app.edge.calls] == ["답 쓰기", "답 검사"]
    assert [set(json.loads(data)) for _, _, data in app.edge.calls] == [
        {"name", "before", "after", "mode"}, {"name", "before", "after", "mode", "text"}]


def unfilled(system, data):
    """값을 받지 못한 `{칸}`이에요. 실행할 때 채우는 칸은 남으면 안 되고, 나머지는 자료에 값이 있어야 해요."""
    names = set(re.findall(r"\{([a-z_]+)\}", system))
    return {name for name in names if "{%s}" % name in llm.PROMPT_SLOTS or IN_DATA.get(name, name) not in data}


@pytest.mark.parametrize("name", ROUTES)
def test_what_each_call_sends(app, seeded_db, name):
    run, rules = ROUTES[name]
    app.db = seeded_db
    run(app)
    called = {site for site, *_ in app.edge.calls}
    # 나가면 안 될 글이라 아예 안 부르게 고친 자리는 빠질 수 있어요.
    assert called <= set(rules) and all(rules[site].지금은_나감 for site in set(rules) - called), (name, called)
    problems, still = [], set()
    for site, system, data in app.edge.calls:
        rule, sent = rules[site], system + "\n" + data
        problems += [f"{site}: 상황 카드의 '{line}' 없음" for line in CARD if rule.card and line not in system]
        problems += [f"{site}: {{{slot}}} 안 채움" for slot in unfilled(system, json.loads(data))]
        leaks = {what for what in {*ALWAYS, *rule.never} - set(rule.sends) if re.search(NEVER[what], sent)}
        problems += [f"{site}: {what} 나감" for what in leaks - set(rule.지금은_나감)]
        still |= {(site, what) for what in leaks}
    assert not problems, (name, sorted(set(problems)))
    for site, rule in rules.items():
        if fixed := [what for what in rule.지금은_나감 if (site, what) not in still]:
            warnings.warn(f"{name} · {site}: {fixed} 이제 안 나가요. {'`지금은_나감`에서' if site in called else '@route에서 자리째'} 지워 주세요")


def call_places():
    """서비스 코드에서 모델에 글을 넘기는 곳과, 바깥 통신 꾸러미를 부르는 파일이에요."""
    places, imports = Counter(), set()

    def visit(node, path, names):
        for child in ast.iter_child_nodes(node):
            inner = (*names, child.name) if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else names
            if isinstance(child, ast.Call) and ast.unparse(child.func) == "ask" and path != "agents/ask.py" and child.args and isinstance(child.args[0], ast.Constant):
                places[path, ".".join(inner)] += 1
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
                size, called = len(child.args) + len(child.keywords), ast.unparse(child.func)
                if ((child.func.attr in ("json", "_call") or called.endswith(").ask")) and (size == 2 or path == "agents/ask.py")
                        or re.search(r"(completions|transcriptions|embeddings|responses|messages)\.create$", called)
                        or child.func.attr == "post" and any("https://" in ast.unparse(arg) for arg in child.args)):
                    places[path, ".".join(inner)] += 1
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                modules = [child.module or ""] if isinstance(child, ast.ImportFrom) else [a.name for a in child.names]
                if any(m.split(".")[0] in ("openai", "anthropic", "google", "litellm", "httpx", "requests", "aiohttp") for m in modules):
                    imports.add(path)
            visit(child, path, inner)

    for folder in ("agents", "apps/api/app"):
        for file in (ROOT / folder).rglob("*.py"):
            path = str(file.relative_to(ROOT))
            if not path.startswith("agents/compare/"):  # 서비스가 쓰지 않는 비교 시험판이에요
                visit(ast.parse(file.read_text(encoding="utf-8")), path, ())
    return places, imports


def test_every_call_place_is_in_the_table():
    places, imports = call_places()
    known = {*SITES.values(), *MORE, *REUSED_SITES, *WRAPPERS, *UNUSED, ("agents/llm.py", "OpenAIModel.json")}
    assert set().union(*REUSED_SITES.values()) <= set(SITES)
    assert set(places) == known, "새 호출 자리는 SITES와 ROUTES에 적고, 없어진 자리는 지워 주세요"
    # 껍데기는 안에서 여러 번 불러도 되지만, 글을 만드는 함수 하나에는 호출이 하나예요.
    assert {place: n for place, n in places.items() if n > 1 and place not in WRAPPERS} == {}
    # 새 꾸러미로 부르는 자리도 놓치지 않아요. 아래 넷은 AI가 아니에요(카카오 로그인·사업자 확인·오류 종류·휴대폰 알림).
    assert imports == {"agents/llm.py", "agents/consultations.py", "agents/photos/jev.py", "agents/rerank.py", API + "core/note_activities.py",
                       API + "core/kakao.py", API + "core/business_verifier.py", API + "modules/documents/reply_service.py",
                       API + "modules/notifications/push.py"}
    assert {site for _, rules in ROUTES.values() for site in rules} == set(SITES)
    # 글을 보내는 자리는 모두 입구의 표(agents/ask.py)에도 있어요. 사진과 소리는 글 입구를 지나지 않아요.
    assert set(ask_door.SITES) == set(SITES) - {"사진 활동 글", "사진 흐림", "상담 받아쓰기", "자료 순서"}
