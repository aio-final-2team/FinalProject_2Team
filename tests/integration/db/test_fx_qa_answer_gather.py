"""[TEST] A 문의 답변도 담당이 모은 근거가 없으면 자료 찾는 AI가 날짜를 넣은 검색어로 근거를 모은다.

12/21 QA '내일 점심 메뉴'와 같은 모양: 자료 종류마다 후보 칸이 다 차는 원에서 내일 식단은 식단 검색 4위라,
질문 원문 고정 검색(종류마다 1등부터 돌아가며 12개)만 하면 답변 AI 후보에서 빠졌다.
"""

import json
from datetime import timedelta

from sqlalchemy import text

from agents.llm import OpenAIModel
from app.core import ai_runs
from app.modules.documents import reply_service as reply
from app.modules.orchestration import entry
from app.modules.orchestration.interfaces import WorkItem
from tests.integration.db.test_a_reply import model, start
from tests.integration.db.test_a_sources import TODAY, upload
from tests.integration.db.test_fx_rev_notice_resume import a_mode as a_mode

QUESTION = "[TEST] 내일 점심 메뉴가 무엇인가요?"
TOMORROW = TODAY + timedelta(days=1)
MENU = f"{TOMORROW:%m-%d} 점심 메뉴: 쌀밥, 미역국, 닭볶음탕"


def org_with_full_kinds():
    # 다른 주 식단 셋은 같은 낱말이 더 자주 나와 고정 검색에서 내일 식단보다 앞선다.
    for week in ("첫째", "둘째", "셋째"):
        upload(f"{week} 주 점심 메뉴 안내 · 점심 메뉴는 주마다 바뀌어요 · 점심 메뉴 표", kind="menu")
    upload(MENU, kind="menu")
    for kind, words in (("notice", "점심 시간 안내"), ("schedule", "점심 뒤 산책 일정"), ("policy", "점심 식사 규정")):
        for n in ("가", "나", "다", "라"):
            upload(f"{words} {n}", kind=kind)


def test_no_source_inquiry_gathers_tomorrow_menu(seeded_db, monkeypatch, a_mode):
    org_with_full_kinds()
    with seeded_db.begin() as conn:
        rid = start(conn, body=QUESTION)
        row = conn.execute(text("SELECT * FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid)).mappings().one()
        event = entry._incident(conn, row)
    queries, runs = [], []

    def gather(self, system, user):
        assert self.role == "GATHER"
        runs.append(ai_runs._current.get().meta)
        data = json.loads(user)
        if data["round"] > 1:
            return dict(calls=[], done=True)
        query = f"{TOMORROW:%m-%d} 점심"
        queries.append((data["asked_on"], query))
        return dict(calls=[dict(tool="documents", args=dict(doc_type="menu", query=query))])

    seen = []
    monkeypatch.setattr(OpenAIModel, "json", gather)
    model(monkeypatch, lambda data: seen.append([c["content"] for c in data["chunks"]])
          or dict(text="", no_evidence=True, evidence=[]))
    reply.draft_answer(event, WorkItem(1, "inquiry"), [])
    first, *_ = seen
    assert MENU in first
    assert {(r["feature"], r["role"], str(r["target_id"])) for r in runs} == {("request", "gather", str(rid))}
    assert queries and seeded_db.pool.checkedout() == 0
