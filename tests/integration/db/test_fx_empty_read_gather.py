"""[TEST] 접수 AI가 고른 조회가 비었거나 예보·법령뿐이어도 원 자료 찾기를 건너뛰지 않는다."""

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from agents.llm import OpenAIModel
from app.mock import seed
from app.modules.daily_notes import ports as notes
from app.modules.documents import reply_service
from app.modules.documents.tools import CHILD_TOOLS
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import intake, lookup, stored
from tests.integration.db.test_fx_fail_public import LAW_TEXT, upstream as upstream
from tests.integration.db.test_pr2fix_d import add_note, add_record

REST = "만 4세 반은 점심 뒤에 조용히 쉬는 시간을 가져요"
QUESTION = "우리 아이는 점심 먹고 자나요, 쉬나요?"  # [TEST] 표시도 검색어가 되어 뺀다


def ask(engine, monkeypatch, body, quotes, query, *sources):
    """자료 찾는 AI는 query로 한 번 찾고, 작성 AI는 인용할 말이 다 있을 때만 답한다."""
    seen = []

    def respond(self, system, user):
        data = json.loads(user)
        seen.append((self.role, data))
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        evidence = [dict(chunk_id=c["chunk_id"], quote=q) for q in quotes for c in data["chunks"] if q in c["content"]]
        if len(evidence) < len(quotes):
            return dict(text="", evidence=[], no_evidence=True)
        return dict(text=f"{quotes[0]}.", evidence=evidence)

    def look(self, system, user):
        data = json.loads(user)
        seen.append((self.role, data))
        return dict(calls=[dict(tool="documents", args=dict(doc_type="policy", query=query))], done=True)

    monkeypatch.setattr(reply_service._Model, "json", respond)
    monkeypatch.setattr(OpenAIModel, "json", look)
    with engine.begin() as conn:
        rid = start(conn, body=body)
    result, = run(engine, rid, Reader({"care_sources": list(sources)}))
    return rid, result, seen


@pytest.mark.parametrize("query", ["조용히 쉬는 시간", "없는낱말"])
def test_empty_child_reads_still_reach_the_school_notice(seeded_db, monkeypatch, query):
    upload(REST, kind="policy")
    upload(f"점심 뒤 다른 반 {REST}", [seed.CLASS_SUN], kind="policy")
    yesterday = TODAY - timedelta(days=1)
    with seeded_db.begin() as conn:
        add_record(conn, yesterday)
        add_note(conn, yesterday)
        intake(conn, day=TODAY)
    reads = {name: Mock(wraps=getattr(notes, name)) for name in CHILD_TOOLS}
    for name, read in reads.items():
        monkeypatch.setattr(notes, name, read)
    picks = [lookup(QUESTION, name, date=str(TODAY)) for name in ("child_records", "daily_notes")]
    rid, result, seen = ask(seeded_db, monkeypatch, QUESTION, [REST], query, *picks)
    assert not result.holds and [role for role, _ in seen] == ["GATHER", "DOCUMENT", "CHECKER"]
    gather = seen[0][1]
    assert gather["found"] == [dict(tool=p["tool"], args=p["args"], count=0, items=[]) for p in picks]
    # 이미 조회한 날이 비었으면 다른 날 기록이나 돌봄 신청을 새로 열지 않는다.
    assert not {tool["name"] for tool in gather["tools"]} & CHILD_TOOLS.keys()
    assert [[c.args[-1] for c in reads[n].call_args_list] for n in ("child_records", "daily_notes")] == [[TODAY]] * 2
    assert not reads["care"].called
    assert "다른 반" not in str(seen) and "블록 놀이" not in str(seen)
    with seeded_db.connect() as conn:
        assert REST in stored(conn, rid)["draft"]["text"]


def test_law_alone_does_not_skip_the_search_and_is_kept(seeded_db, monkeypatch, upstream):
    policy = "복귀 서류는 확인서"
    upload(policy, kind="policy")
    question = "감염병 등교 중지 법령과 우리 원에 다시 올 때 낼 것을 알려 주세요."
    pick = lookup("감염병 등교 중지 법령", "law_article", key="infection")
    _, result, seen = ask(seeded_db, monkeypatch, question, [policy, LAW_TEXT], "복귀 서류", pick)
    assert not result.holds and [role for role, _ in seen] == ["GATHER", "DOCUMENT", "CHECKER"]
    assert not {tool["name"] for tool in seen[0][1]["tools"]} & CHILD_TOOLS.keys()
