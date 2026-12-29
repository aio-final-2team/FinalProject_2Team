"""[TEST] 원 일정과 식단은 AI가 고른 기간으로 찾고, 찾은 날짜와 쉬는 날이 답까지 이어진다."""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agents.graphs import gather
from agents.graphs.role_tools import Toolbox
from app.modules.documents import reply_service, tools
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem

TODAY = date(2026, 12, 22)

def test_period_is_split_by_what_one_read_can_hold_and_kept_within_a_year():
    assert tools.spans("calendar", {"date": "2026-12-22"}, TODAY) == [(TODAY, TODAY)]
    assert tools.spans("meals", {"date": "2027-01-01", "until": "2027-02-05"}, TODAY) == [
        (date(2027, 1, 1), date(2027, 1, 31)), (date(2027, 2, 1), date(2027, 2, 5))]
    assert tools.spans("calendar", {"date": "2020-01-01", "until": "2030-01-01"}, TODAY)[0][0] == date(2025, 12, 21)
    for wrong in ({}, {"date": "내일"}, {"date": "2026-12-22", "until": "2026-12-21"}, {"date": "2030-01-01"}, {"query": "재롱잔치"}):
        with pytest.raises(ValueError):
            tools.spans("calendar", wrong, TODAY)

def test_reader_opens_the_periods_the_ai_chose():
    org, room, parent, child = (uuid4() for _ in range(4))
    scope = Scope(org, room, parent, TODAY, child_id=child, guardian_id=parent)
    asked, calls = "1월 소풍이 언제고 카레는 언제 나와요?", []
    sources = [dict(tool="calendar", quote="소풍", args=dict(date="2027-01-01", until="2027-01-31")),
               dict(tool="meals", quote="카레", args=dict(date="2027-01-01", until="2027-02-10")),
               dict(tool="calendar", quote="소풍", args=dict(query="소풍"))]
    row = dict(chunk_id=7, content="1/14(목) 눈썰매장", day_lines=["소풍: 2027-01-14(목). 원이 확인했다"], score=1.0)
    reply = SimpleNamespace(calendar=lambda conn, org, scope, job, *span: calls.append(span) or [row])
    box = Toolbox(SimpleNamespace(reply=reply, transaction=lambda: memoryview(b"")), Incident(org, child, "request", child, 1, "inquiry", scope, "[TEST]"),
                  WorkItem(1, "inquiry"), dict(asked_on=TODAY, care_sources=sources))
    reads = box.reply_reads(asked)
    assert reads == [("calendar", dict(date="2027-01-01", until="2027-01-31")), ("meals", dict(date="2027-01-01", until="2027-01-31")),
                     ("meals", dict(date="2027-02-01", until="2027-02-10"))]
    assert box.call(*reads[0]) == [row] == box.sources and calls == [(date(2027, 1, 1), date(2027, 1, 31))]

def test_day_facts_survive_the_candidate_limit_and_the_same_chunk_found_twice():
    words = [dict(chunk_id=n, content=f"안내 {n}", score=0.9) for n in range(20)]
    days = [dict(chunk_id=n, content="짧은 줄", score=1.0, day_lines=[f"사실 {n}"]) for n in range(15, 35)]
    picked = {c["chunk_id"]: c for c in gather.pick_candidates([words, days])}
    assert set(range(15, 35)) <= set(picked) and len(picked) == 20 + gather.MAX_CANDIDATES
    assert picked[15]["day_lines"] == ["사실 15"] and picked[15]["content"] == "안내 15"  # 같은 조각이면 더 많이 담은 본문
    seen, = gather._items([days[0]])
    assert seen["day_lines"] == ["사실 15"]

def test_reread_keeps_only_given_lines_when_found_by_day_alone():
    now = dict(chunk_id=7, content="12월 소식\n재롱잔치 12/18(금)\n준비물 안내")
    day = dict(chunk_id=7, content="재롱잔치 12/18(금)", score=1.0, day_lines=["재롱잔치: 2026-12-18(금)"])
    assert reply_service._reread(now, [day])["content"] == day["content"]
    both = reply_service._reread(now, [day, dict(chunk_id=7, content=now["content"], score=0.4)])
    assert (both["content"], both["day_lines"], both["score"]) == (now["content"], day["day_lines"], 0.4)
    assert "day_lines" not in reply_service._reread(now, [dict(chunk_id=7, content="", score=0.4)])


def test_internal_day_field_never_reaches_gather_writer_or_checker():
    import json
    from agents.ask import NO_PERSON, Door
    from agents.graphs.answer import write_answer
    from tests.unit.test_ask import Outside

    source = dict(chunk_id=7, content="숲놀이: 2027-01-14", score=1.0,
                  day_lines=["숲놀이: 2027-01-14(목). 원이 확인했다"])
    tools = SimpleNamespace(specs=lambda: [dict(name="calendar", description="원 일정", args=["date"])],
                            call=lambda name, args: [source])
    reader = Outside(lambda data: dict(calls=[dict(tool="calendar", args=dict(date="2027-01-14"))], done=False)
                     if data["round"] == 1 else dict(calls=[], done=True))
    found = gather.gather("숲놀이 언제예요?", tools, Door("자료 찾기", NO_PERSON, model=reader), today=TODAY)
    writer = Outside(dict(text="숲놀이는 1월 14일이에요.", evidence=[dict(chunk_id=7, quote=source["content"])],
                          no_evidence=False, conflict=False))
    checker = Outside(dict(passed=True, issues=[]))
    result = write_answer("숲놀이 언제예요?", found, Door("답 쓰기", NO_PERSON, model=writer),
                          Door("답 검사", NO_PERSON, model=checker), today=TODAY)
    assert result["check_result"]["passed"] and found[0]["day_lines"] == source["day_lines"]
    sent = [message for model in (reader, writer, checker) for message in model.sent]
    assert len(reader.sent) == 2 and len(writer.sent) == len(checker.sent) == 1
    assert sum((system + user).count("day_lines") for system, user in sent) == 0
    assert json.loads(reader.sent[-1][1])["found"][0]["items"][0]["원 일정과 식단"] == source["day_lines"]
    for model in (writer, checker):
        assert json.loads(model.sent[0][1])["chunks"][0]["원 일정과 식단"] == source["day_lines"]
