"""[TEST] A 분류 호출은 근거 조회 지시가 붙어도 최상위 intent를 받아 알림 글을 notice로 둔다."""

import json
import os
from datetime import date
from types import SimpleNamespace

import pytest

from agents.graphs.role_tools import SourceClassifier
from agents.llm import OpenAIModel
from app.modules.orchestration import entry
from app.modules.requests import supervisor

NOTICES = (
    "하늘이 오늘 여벌 옷 한 벌 가방에 넣어 보냈어요. 전달만 드려요. 답장은 필요 없어요.",
    "어제 줄넘기 얘기 남긴 리아네예요. 집에 있던 줄은 사촌에게 줘서 이번 주엔 개인 줄 없이 보낼 예정이에요.",
)
QUESTION = "귀가 변경 신청 방법이 궁금해요."


class _Run:
    """분류 호출만 쓰는 A 실행 대역이다. 감독 모델 감싸기는 제품의 `_Run.json`을 그대로 쓴다."""

    # [TEST] 감독 호출 기록(incident_run)이 읽는 사건 칸도 채운다.
    event = SimpleNamespace(request_type="inquiry", source_kind="request", source_id=None, org_id=None,
                            scope=SimpleNamespace(child_id=None), trace_id="[TEST]")
    plan = {}
    body = ""
    json = entry._Run.json


def _classify(monkeypatch, body):
    monkeypatch.setattr(supervisor, "request_names", lambda req: [])
    monkeypatch.setattr(supervisor, "request_target", lambda req: {})
    run = _Run()
    planner = SourceClassifier(run, "inquiry", date(2026, 12, 9))
    proposal = supervisor.classify_request("inquiry", supervisor.safe_body(body), planner)
    return supervisor.validate_proposal("inquiry", body, proposal)


@pytest.mark.parametrize(("body", "intent"), [(NOTICES[0], "notice"), (NOTICES[1], "notice"), (QUESTION, "ask")])
def test_classification_call_asks_for_top_level_intent(monkeypatch, body, intent):
    calls = []

    def send(self, system, user):
        calls.append(system)
        return json.dumps(dict(topic_key="other", urgency="normal", risk_level="normal", intent=intent, items=[]))

    monkeypatch.setattr(OpenAIModel, "_call", send)
    assert _classify(monkeypatch, body)["intent"] == intent
    system, = calls
    # 근거 조회 지시 뒤에 붙는 항목 지시가 최상위 intent를 다시 요구한다.
    assert system.index("care_sources") < system.index("최상위 intent도 위 분류 규칙대로 빠짐없이 적는다.")


LIVE = os.getenv("YCCMP_LIVE_INTENT") == "1" and os.getenv("OPENAI_API_KEY") and os.getenv("LLM_MODEL_SUPERVISOR")


@pytest.mark.skipif(not LIVE, reason="실제 모델 확인은 YCCMP_LIVE_INTENT=1과 모델 키가 있을 때만")
@pytest.mark.parametrize(("body", "intent"), [(NOTICES[0], "notice"), (NOTICES[1], "notice"), (QUESTION, "ask")])
def test_live_model_keeps_notice_and_ask_apart(monkeypatch, body, intent):
    assert [_classify(monkeypatch, body)["intent"] for _ in range(3)] == [intent] * 3
