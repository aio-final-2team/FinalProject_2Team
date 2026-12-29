"""[TEST] 답 쓰기가 읽을 일정을 기간으로 고를 때, 행사 한 번은 한 줄이고 못 담은 기간은 밝힌다."""

from dataclasses import replace
from datetime import date, timedelta
from uuid import uuid4

from app.core import config, schedule
from app.modules.documents import day_sources

TODAY = date(2026, 12, 7)
DOC = uuid4()


def row(title, day, *, occasion=None, status="pending", **more):
    more = dict(end_date=None, closed=False, evidence={}) | more
    return dict(id=uuid4(), document_id=DOC, title=title, date=day, status=status, occasion=occasion or uuid4(), **more)


def facts(rows, checks=()):
    picked, left = day_sources.pick_events(rows, checks, TODAY)
    return [fact for _, fact in picked], left


def test_weekly_event_is_one_line_and_does_not_push_out_the_graduation():
    days = [date(2026, 12, 9) + timedelta(days=7 * n) for n in range(30)]
    weekly = dict(series="묶음", weekdays=["수"], first=str(days[0]), last=str(days[-1]))
    found, left = facts([row("숲 놀이", day, evidence=weekly) for day in days] + [row("졸업식", date(2027, 2, 19), status="confirmed")])
    assert found == ["숲 놀이: 2026-12-09부터 2027-06-30까지 매주 수요일. 자료에 적힌 대로고 원이 확인하기 전이다",
                     "졸업식: 2027-02-19(금). 원이 확인했다"] and left == []


def test_coming_events_come_first_and_the_rest_is_named_as_unread():
    ahead = [row(f"앞 {n}", TODAY + timedelta(days=n)) for n in range(58)]
    past = [row(f"지난 {n}", TODAY - timedelta(days=n)) for n in range(1, 6)]
    found, left = facts(past + ahead)
    assert found[0].startswith("앞 0") and [fact.split(":")[0] for fact in found[-2:]] == ["지난 1", "지난 2"]
    assert left == ["2026년 12월 5일 전 원 일정 3건"]
    ahead += [row(f"먼 {n}", date(2027, 6, 1) + timedelta(days=n)) for n in range(9)]
    assert facts(past + ahead)[1] == ["2027년 6월 2일 뒤 원 일정 7건", "2026년 12월 7일 전 원 일정 5건"]


def test_one_event_in_two_notices_is_one_line_and_the_chosen_day_wins():
    same = uuid4()
    rows = [row("재롱잔치", date(2026, 12, 17), occasion=same), row("재롱잔치", date(2026, 12, 18), occasion=same, status="confirmed")]
    assert facts(rows)[0] == ["재롱잔치: 2026-12-18(금). 원이 확인했다"]


def test_disputed_day_is_not_told():
    line = dict(chunk=0, line=1)
    rows = [row("재롱잔치", date(2026, 12, 18), evidence=line), row("산타 행사", date(2026, 12, 23), evidence=line | dict(line=2))]
    check = dict(id=uuid4(), facts=[dict(line, document_id=str(DOC), days=["2026-12-18"])])
    found, _ = facts(rows, [check])
    assert "확인 중" in found[0] and "18" not in found[0] and "2026-12-23(수)" in found[1]


def test_only_a_confirmed_or_calendar_closed_day_is_told_as_closed(monkeypatch):
    span = dict(end_date=date(2027, 1, 3), closed=True)
    vacation = row("겨울방학", date(2026, 12, 24), **span)
    assert facts([vacation])[0] == ["겨울방학: 2026-12-24(목)부터 2027-01-03(일)까지. 자료에 적힌 대로고 원이 확인하기 전이다. 쉬는 날이라고 단정하지 않는다"]
    assert facts([row("겨울방학", date(2026, 12, 24), status="confirmed", **span)])[0] == [
        "겨울방학: 2026-12-24(목)부터 2027-01-03(일)까지 원이 쉬는 날. 원이 확인했다"]
    monkeypatch.setattr(schedule, "settings", replace(config.settings, holidays=(date(2026, 12, 25),)))
    assert "원이 쉬는 날" in facts([row("성탄절", date(2026, 12, 25), closed=True)])[0][0]


def test_sources_keep_only_written_lines_and_whole_chunk_when_line_is_unknown(monkeypatch):
    body = {0: (7, ["12월 소식", "재롱잔치 12/18(금)", "산타 행사 12/23(수)"]), 1: (8, ["졸업식은 2월에 해요"])}
    chunks = {7: dict(chunk_id=7, document_title="소식", effective_from=None, location="", content="\n".join(body[0][1])),
              8: dict(chunk_id=8, document_title="소식", effective_from=None, location="졸업", content=body[1][1][0])}
    places = {"산타": day_sources._place(body, dict(chunk=0, line=3)), "잔치": day_sources._place(body, dict(chunk=0, line=2)),
              "졸업식": day_sources._place(body, {}, "졸업식"), "모름": day_sources._place(body, dict(chunk=-1, line=1), "없는 이름")}
    assert places["졸업식"][0] == 8 and places["모름"] == (7, 0, None)
    found = [(places[name], name) for name in ("산타", "잔치", "졸업식")]
    assert day_sources._sources(found, chunks)[0]["content"] == chunks[7]["content"]
    monkeypatch.setattr(day_sources, "MAX_CANDIDATES", 1)
    first, second = day_sources._sources(found, chunks)
    assert first["content"] == "재롱잔치 12/18(금)\n산타 행사 12/23(수)" and first["day_lines"] == ["산타", "잔치"]
    assert (second["content"], second["location"], first["location"]) == ("졸업식은 2월에 해요", "졸업", "본문")
    hidden = {7: chunks[7] | dict(content="12월 소식\n산타 행사 12/23(수)")}  # 시키는 말처럼 보여 뺀 문단의 줄은 근거로 쓰지 않아요
    assert set(day_sources._open(places, lambda keys: hidden)[1]) == {"산타", "모름"}


def test_changed_day_stays_out_of_whole_chunks_and_manual_event_sources():
    lost, waiting, normal = "재롱잔치 12/17(목)", "운동회 12/20(일)", "산타 행사 12/23(수)"
    chunk = dict(chunk_id=7, document_title="소식", effective_from=None, location="본문",
                 content="\n".join((lost, waiting, normal)), open_lines=[
                     dict(text=lost, value="12/17", state="바뀜"),
                     dict(text=waiting, value="12/20", state="원에 확인 중")])
    for number, line in ((3, normal), (0, None)):
        source, = day_sources._sources([((7, number, line), "산타 행사: 12/23")], {7: chunk})
        assert lost not in source["content"]
        assert waiting in source["content"] and normal in source["content"]
        assert source["open_lines"][1]["state"] == "원에 확인 중"
    assert lost in chunk["content"]  # 원 자료 자체는 바꾸지 않아요.


def test_unasked_closed_events_are_confirmed_only(monkeypatch):
    rows = [row(name, TODAY, closed=closed, status=status) for name, closed, status in
            (("확인 전 휴원", True, "pending"), ("확인한 휴원", True, "confirmed"), ("행사", False, "pending"))]
    monkeypatch.setattr(day_sources.calendar, "ledger", lambda *_: (rows, []))
    monkeypatch.setattr(day_sources, "_bodies", lambda *args: {DOC: {0: (7, ["원문"])}})
    read = lambda ids: {7: dict(chunk_id=7, content="원문", document_title="소식", location="", effective_from=None)}
    found = lambda **kw: str(day_sources.events(None, None, TODAY, TODAY, TODAY, read, **kw))
    assert "확인한 휴원" in found(closed=True) and "확인 전 휴원" not in found(closed=True) and "행사:" not in found(closed=True)
    assert "확인 전 휴원" in found() and "확인 전 휴원" not in found(confirmed_closed=True)


def test_nearby_meals_are_only_today_and_next_school_day(monkeypatch):
    calls = []
    monkeypatch.setattr(day_sources.calendar, "closed_spans", lambda *_: [(TODAY + timedelta(days=1), TODAY + timedelta(days=2))])
    monkeypatch.setattr(day_sources, "events", lambda *args, **kw: calls.append((args[2:4], kw)) or [])
    monkeypatch.setattr(day_sources, "meals", lambda *args, **kw: calls.append(args[3:5]) or [])
    assert day_sources.nearby(None, None, None, TODAY, None) == []
    assert calls == [((TODAY, TODAY + timedelta(days=30)), {"confirmed_closed": True}),
                     (TODAY, TODAY), (TODAY + timedelta(days=3), TODAY + timedelta(days=3))]
