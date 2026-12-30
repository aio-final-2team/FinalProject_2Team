"""[TEST] 말로 시킨 일의 확인 카드: AI는 대상과 값만 고르고, 번호·지금 값·문장은 코드가 채워요. 실제 모델은 부르지 않아요."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from agents.graphs.gather import gather
from app.core import staff_ask
from app.core.action_cards import STUCK
from app.modules.consultations.schedule_offers import NO_DOCUMENT
from app.modules.documents.tools import StaffToolbox

TODAY = date(2026, 12, 28)
KID = {"id": "kid-1", "name": "하늘", "classroom_id": "class-1"}
DOC = {"chunk_id": 7, "document_title": "[TEST] 1월 안내", "location": "본문", "score": 0.6, "content": "1월 21일 눈썰매 체험"}
SOURCES = {7: {"document_id": "doc-7", "title": "[TEST] 1월 안내", "location": "본문", "effective_date": None}}


def event(number, title, day, end=None, closed=False, confirmed=True):
    return {"event_id": f"id-{number}" if confirmed else None, "title": title, "date": day, "end_date": end, "closed": closed,
            "confirmed": confirmed, "document_id": f"doc-{number}", "document_title": "[TEST] 통신문",
            "candidate_id": None if confirmed else f"id-{number}", "occasion": f"once-{number}", "series": None,
            "sources": [{"document_id": f"doc-{number}"}]}


EVENTS = [event(1, "소방 훈련", date(2026, 12, 4)), event(2, "참관 수업", date(2027, 1, 13)), event(3, "참관 수업", date(2027, 1, 22)),
          event(4, "겨울방학", date(2026, 12, 30), date(2027, 1, 2), closed=True), event(5, "견학", date(2027, 1, 15), confirmed=False)]
LIST = [("events_to_change", {})]
FIND = [("documents", {"doc_type": "notice", "query": "눈썰매"})]


def ask(monkeypatch, *rounds, question="[TEST] 말", role="teacher", kids=(KID,), other=False, class_docs=None, found=None):
    used, left = [], [[{"tool": name, "args": args} for name, args in calls] for calls in rounds]
    class_docs = ("doc-1", "doc-2", "doc-3", "doc-5", "doc-7") if class_docs is None and role == "teacher" else class_docs or ()

    def model(kind, **_):
        def reply(system, user):
            used.append(kind)
            if kind == "GATHER":
                return {"calls": left.pop(0) if left else [], "done": not left}
            return {"passed": True, "issues": []} if kind == "CHECKER" else {
                "text": "[TEST] 답", "evidence": [], "no_evidence": True, "conflict": False}
        return SimpleNamespace(json=reply)

    monkeypatch.setattr("agents.ask.OpenAIModel", model)
    offers = staff_ask.staff_offers(SimpleNamespace(role=role), question, TODAY,
                                    lambda start, end: [e for e in EVENTS if start <= e["date"] <= end],
                                    SOURCES, class_docs, list(kids), other)
    result = staff_ask.respond(question, lambda kind, query: (found or {"notice": [DOC]}).get(kind, []), SOURCES, offers=offers, role=role)
    return result["answer"], result.get("actions", []), used


def move(refs, day="", end=""):
    return ("move_event", {"refs": refs, "date": day, "end_date": end})


def test_move_card_has_real_ids_and_both_values(monkeypatch):
    answer, [card], used = ask(monkeypatch, LIST, [move(["e1"], "2026-12-17")])
    assert used == ["GATHER", "GATHER"] and answer == staff_ask.READY  # 답 쓰는 AI는 부르지 않아요
    assert (card["kind"], card["before"][0]["text"], card["after"][0]["text"]) == ("event_move", "12월 4일 (금)", "12월 17일 (목)")
    assert card["steps"] == [{"method": "POST", "path": "/api/v1/calendar/events", "body": {
        "document_id": "doc-1", "title": "소방 훈련", "date": "2026-12-17", "end_date": None, "closed": False,
        "replaces": {"event_id": "id-1", "date": "2026-12-04", "end_date": None, "closed": False}}}]


@pytest.mark.parametrize(("rounds", "role", "said"), [
    ((LIST, [move(["e2", "e3"], "2027-01-20")]), "teacher", "어느 일정인가요? 지금 날짜와 같이 다시 말씀해 주세요.\n· 참관 수업 2027년 1월 13일 (수)\n· 참관 수업 2027년 1월 22일 (금)"),
    ((LIST, [move(["e1"])]), "teacher", "‘소방 훈련’ 날짜를 몇 월 며칠로 바꿀까요?"),
    ((LIST, [move([], "2027-01-20")]), "teacher", "원 일정에서 그 일정을 찾지 못했어요. 일정 이름이나 지금 날짜를 알려 주세요."),
    ((LIST, [move(["e1"], "2026-12-04")]), "teacher", "‘소방 훈련’ 일정은 이미 12월 4일 (금)이에요."),
    ((LIST, [move(["e2"], "2027-01-22")]), "teacher", "‘참관 수업’ 일정은 2027년 1월 22일 (금)에 이미 하나 있어요. 원 일정에서 확인해 주세요."),
    ((LIST, [move(["e4"], "2027-01-04")]), "teacher", "쉬는 날은 원장님만 정할 수 있어요."),
    (([("set_closed_day", {"date": "2027-01-04"})],), "teacher", "쉬는 날은 원장님만 정할 수 있어요."),
    (([("set_closed_day", {"refs": ["e1"], "cancel": "yes"})],), "teacher", "쉬는 날은 원장님만 정할 수 있어요."),
    (([("add_event", {"title": "견학"})],), "teacher", "‘견학’ 날짜는 몇 월 며칠인가요?"),
    ((FIND, [("add_event", {"title": "견학", "date": "2027-01-20"})]), "teacher",
     "이 일정이 적힌 자료가 없어서 넣을 수 없어요. 통신문을 먼저 올려 주세요."),
    (([("add_busy", {"date": "2026-12-29", "kind": "meeting"})],), "teacher", "몇 시부터 몇 시까지인가요?"),
    (([("add_record", {"operation": "create", "body": "말"})],), "teacher", "누구 이야기인가요? 맡은 반 아이 이름으로 알려 주세요."),
    (([("add_record", {"operation": "create", "child": "하늘"})],), "teacher", "하늘 기록에 어떤 말을 남길까요?"),
    (([("add_record", {"child": "하늘", "body": "말"})],), "director", "관찰 기록은 담임 선생님만 남길 수 있어요."),
])
def test_missing_or_unclear_asks_one_thing_without_a_card(monkeypatch, rounds, role, said):
    assert ask(monkeypatch, *rounds, role=role, question="[TEST] 13일 참관 수업")[:2] == (said, [])


def test_two_clear_targets_make_two_cards_and_never_more_than_three(monkeypatch):
    _, cards, _ = ask(monkeypatch, LIST, [move(["e1"], "2027-01-08"), move(["e2"], "2027-01-08")], question="[TEST] 소방 훈련이랑 13일 참관 수업")
    assert [card["steps"][0]["body"]["replaces"]["event_id"] for card in cards] == ["id-1", "id-2"]
    answer, cards, _ = ask(monkeypatch, LIST, [move([f"e{n}"], "2027-02-01") for n in (1, 2, 3, 5)], question="[TEST] 소방 훈련, 13일과 22일 참관 수업, 견학")
    assert len(cards) == 3 and staff_ask.TOO_MANY in answer


def test_refs_are_only_what_the_ai_saw_in_an_earlier_round(monkeypatch):
    """목록과 같은 차례에 고르거나 없는 ref를 지어내면 카드가 되지 않고, 다음 차례에 고칠 수 있어요."""
    assert len(ask(monkeypatch, [*LIST, move(["e1"], "2026-12-17")], [move(["e1"], "2026-12-18")])[1]) == 1
    assert ask(monkeypatch, LIST, [move(["e99"], "2026-12-17")], [move(["id-1"], "2026-12-17")])[1] == []


@pytest.mark.parametrize("calls", [
    [move(["e2"], "2027-01-25"), move(["e3"], "2027-01-25")],  # 하나씩 나눠 불러요 (12/28 측정 D22)
    [move(["e2"], "2027-01-25")],                              # 하나를 마음대로 골라요
    [move(["e3"])],
])
def test_same_name_events_never_make_a_card_without_the_day(monkeypatch, calls):
    answer, cards, _ = ask(monkeypatch, LIST, calls, question="[TEST] 참관수업 날짜를 1월 25일로 옮겨 줘")
    assert cards == [] and answer.startswith("어느 일정인가요?") and answer.count("· 참관 수업") == 2


@pytest.mark.parametrize(("said", "ref", "to", "made"), [
    ("1월 13일 참관 수업을 1월 14일로", "e2", "2027-01-14", 1), ("22일 참관 수업을 다음 주 금요일로", "e3", "2027-01-08", 1),
    ("1월 13일 참관 수업을 1월 14일로", "e3", "2027-01-14", 0), ("참관 수업을 1월 13일로", "e2", "2027-01-13", 0)])
def test_same_name_events_need_the_day_the_teacher_said(monkeypatch, said, ref, to, made):
    assert len(ask(monkeypatch, LIST, [move([ref], to)], question="[TEST] " + said)[1]) == made


def test_ai_that_says_done_too_early_still_gets_the_next_round(monkeypatch):
    """목록만 보거나 값이 틀렸는데 끝났다고 해도 한 번 더 고르게 해요. 끝내 못 만들면 자료 답 대신 그렇다고 말해요."""
    sent, plan = [], [LIST[0], move(["e9"], "2026-12-17"), move(["e1"], "2026-12-17")]

    def reply(system, user):
        sent.append((system, json.loads(user)))
        name, args = plan[len(sent) - 1]
        return {"calls": [{"tool": name, "args": args}], "done": True}

    offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), "[TEST] 말", TODAY, lambda start, end: EVENTS, SOURCES, class_docs=("doc-1",))
    box = StaffToolbox(lambda kind, query: [], offers)
    gather("[TEST] 말", box, SimpleNamespace(json=reply), today=TODAY)
    assert len(sent) == 3 and len(box.actions) == 1 and not box.stuck
    assert "다음 주: 2027-01-04(월)" in sent[0][0] and "2027-01-08(금)" in sent[0][0]
    answer, cards, _ = ask(monkeypatch, LIST, [move(["e9"], "2026-12-17")], [])
    assert (answer, cards) == (STUCK, [])


def test_listing_comes_with_the_first_try_and_the_same_try_then_works(monkeypatch):
    assert len(ask(monkeypatch, [move(["e1"], "2026-12-17")], [move(["e1"], "2026-12-17")])[1]) == 1


def test_two_jobs_that_need_different_rounds_both_become_cards(monkeypatch):
    busy = ("add_busy", {"date": "2026-12-29", "start": "14:00", "end": "15:00"})
    assert [card["kind"] for card in ask(monkeypatch, [busy, *LIST], [move(["e1"], "2026-12-17")])[1]] == ["busy_add", "event_move"]


def test_unconfirmed_event_becomes_an_add_card_that_tells_the_written_date(monkeypatch):
    [card] = ask(monkeypatch, LIST, [move(["e5"], "2027-01-20")])[1]
    assert card["kind"] == "event_add" and card["before"] is None and card["steps"][0]["body"]["replaces"] == {
        "event_id": "id-5", "date": "2027-01-15", "end_date": None, "closed": False}
    assert card["note"] == "자료에는 2027년 1월 15일 (금)로 적혀 있어요."


def test_adding_an_event_the_ledger_already_read_confirms_that_line(monkeypatch):
    """AI가 줄인 이름으로 골라도, 옮긴 문장에 장부의 이름이 있으면 새로 넣지 않고 그 줄을 확인해요."""
    before, written = EVENTS, event(7, "눈썰매 체험", date(2027, 1, 21), confirmed=False)
    monkeypatch.setitem(globals(), "EVENTS", [*before, written])
    args = {"ref": "d1", "quote": "1월 21일 눈썰매 체험", "title": "눈썰매", "date": "2027-01-21"}
    [card] = ask(monkeypatch, FIND, [("add_event", args)])[1]
    assert (card["steps"][0]["body"]["title"], card["steps"][0]["body"]["replaces"]["event_id"]) == ("눈썰매 체험", "id-7")
    monkeypatch.setitem(globals(), "EVENTS", [*before, written | {"confirmed": True, "event_id": "id-7"}])
    assert ask(monkeypatch, FIND, [("add_event", args)])[:2] == ("‘눈썰매 체험’ 일정은 이미 2027년 1월 21일 (목)에 있어요.", [])


@pytest.mark.parametrize("confirmed", [False, True])
def test_reworded_ledger_title_uses_even_a_truncated_source_quote(monkeypatch, confirmed):
    body = "신청서를 1월 21일까지 내 주세요. " + "[TEST] 추가 안내 " * 40
    row = event(7, "신청서 제출", date(2027, 1, 21), confirmed=confirmed)
    from app.core.calendar import confirmed_item

    extracted = dict(id="id-7", document_id="doc-7", document_title="[TEST] 소식", title=row["title"],
                     date=row["date"], end_date=None, closed=False, kind="period", occasion="once-7",
                     status="confirmed" if confirmed else "pending", evidence={"quote": body[:300]})
    row["sources"] = confirmed_item(extracted)["sources"]
    assert len(body) > 300 and body[:300] in body and row["title"] not in body
    monkeypatch.setitem(globals(), "EVENTS", [row])
    args = {"ref": "d1", "quote": body[:300], "title": row["title"], "date": "2027-01-21"}
    answer, cards, _ = ask(monkeypatch, FIND, [("add_event", args)], found={"notice": [DOC | {"content": body}]})
    if confirmed:
        assert cards == [] and "이미" in answer
    else:
        assert len(cards) == 1
        assert cards[0]["steps"][0]["body"]["replaces"]["event_id"] == "id-7"


def test_add_event_uses_the_document_the_ai_picked(monkeypatch):
    [card] = ask(monkeypatch, FIND, [("add_event", {"ref": "d1", "quote": "1월 21일 눈썰매 체험", "title": "눈썰매 체험", "date": "2027-01-21"})])[1]
    assert card["steps"][0]["body"]["document_id"] == "doc-7" and card["note"] == "‘[TEST] 1월 안내’에 있는 일정이에요."


@pytest.mark.parametrize("when", ["1월 21일(목)", "1월 22일", "1월 21일(금)", "날짜 미정"])
def test_new_event_name_and_date_doubts_show_the_source_for_a_person(monkeypatch, when):
    body = f"[TEST] 신청서를 {when}까지 내 주세요."
    args = {"ref": "d1", "quote": body, "title": "신청서 제출", "date": "2027-01-21"}
    _, cards, _ = ask(monkeypatch, FIND, [("add_event", args)], found={"notice": [DOC | {"content": body}]})
    assert len(cards) == 1 and body in cards[0]["note"]
    assert cards[0]["steps"][0]["body"]["title"] == args["title"]


def test_new_reworded_name_still_requires_an_actual_source_quote(monkeypatch):
    args = {"ref": "d1", "quote": "[TEST] 원문에 없는 1월 21일 안내", "title": "신청서 제출", "date": "2027-01-21"}
    assert ask(monkeypatch, FIND, [("add_event", args)])[1] == []


@pytest.mark.parametrize("body,quote,accepted,show_source", [
    ("[TEST] | 목 | 17 | 산타 잔치 |", "산타 잔치", True, True),
    ("[TEST] 산타 잔치 12/17 10:30", "산타 잔치 12/17 10:30", True, False),
    ("[TEST] 산타 잔치 12/17 10:30", "원문에 없는 12/17 안내", False, False),
])
def test_new_card_checks_raw_quote_and_leaves_date_doubts_to_a_person(monkeypatch, body, quote, accepted, show_source):
    args = {"ref": "d1", "quote": quote, "title": "산타 잔치", "date": "2026-12-17"}
    _, cards, _ = ask(monkeypatch, FIND, [("add_event", args)], found={"notice": [DOC | {"content": body}]})
    assert bool(cards) == accepted
    if cards:
        assert ("원문 · " in cards[0]["note"]) == show_source
        assert not show_source or quote in cards[0]["note"]


@pytest.mark.parametrize("first", [
    {"ref": "d1", "quote": "", "title": "눈썰매 체험"},                          # 문장을 안 옮김
    {"ref": "d1", "quote": "1월 21일 눈썰매 체험", "title": "눈썰매 체험"},       # 다른 자료에 있는 문장 (12/28 측정 A5)
    {"ref": "", "quote": "", "title": "눈썰매 체험"},                            # 한 종류만 찾고 없다고 함
])
def test_add_event_needs_the_line_that_names_it(monkeypatch, first):
    """고른 자료에 그 일정이 안 적혀 있으면 서버가 네 종류를 다 찾아 본문을 보여 주고 한 번 더 고르게 해요."""
    vacation = DOC | {"chunk_id": 8, "document_title": "[TEST] 방학 안내", "content": "겨울방학은 12월 30일부터예요", "score": 0.1}
    monkeypatch.setitem(SOURCES, 8, SOURCES[7] | {"document_id": "doc-8"})
    look = [("documents", {"doc_type": "schedule", "query": "눈썰매"})]
    add = lambda **args: [("add_event", {"date": "2027-01-21", **args})]  # noqa: E731
    found = {"schedule": [vacation], "notice": [DOC]}
    fixed = add(ref="d2", quote="1월 21일  눈썰매\n체험", title="눈썰매 체험")  # 빈칸·줄바꿈은 달라도 돼요
    [card] = ask(monkeypatch, look, add(**first), fixed, found=found)[1]
    assert card["steps"][0]["body"]["document_id"] == "doc-7"
    for rest in ([], add(**first)):
        assert ask(monkeypatch, look, add(**first), rest, found=found)[:2] == (NO_DOCUMENT, [])


def test_director_sets_and_removes_closed_days(monkeypatch):
    closed = lambda **args: [("set_closed_day", args)]  # noqa: E731
    [turned] = ask(monkeypatch, LIST, closed(refs=["e1"]), role="director")[1]
    assert [row[1]["text"] for row in (turned["before"], turned["after"])] == ["보통 일정", "쉬는 날"]
    assert turned["kind"] == "event_closed" and turned["steps"][0]["body"]["closed"] is True
    [added] = ask(monkeypatch, FIND, closed(refs=["d1"], title="눈썰매 체험", quote=DOC["content"], date="2027-01-21"), role="director")[1]
    assert added["steps"][0]["body"]["closed"] is True and "replaces" not in added["steps"][0]["body"]
    [gone] = ask(monkeypatch, LIST, closed(refs=["e4"], cancel="yes"), role="director")[1]
    assert gone["after"][0]["text"] == "원 일정에서 빠져요" and gone["steps"] == [{"method": "DELETE", "body": None,
        "path": "/api/v1/calendar/events/id-4?if_date=2026-12-30&if_end_date=2027-01-02&if_closed=true"}]
    answer, cards, _ = ask(monkeypatch, FIND, closed(refs=["d1"], title="눈썰매 체험", quote=DOC["content"], date="2027-01-21"), role="director", class_docs=["doc-7"])
    assert cards == [] and answer == "쉬는 날은 원 전체 자료로만 정할 수 있어요."


def test_moving_only_the_start_keeps_the_length(monkeypatch):
    [card] = ask(monkeypatch, LIST, [move(["e4"], "2027-01-05")], role="director")[1]
    body = card["steps"][0]["body"]
    assert (card["kind"], body["date"], body["end_date"], body["closed"]) == ("event_move", "2027-01-05", "2027-01-08", True)


def test_record_keeps_the_teachers_own_words(monkeypatch):
    said = "하늘이가 오늘 동생한테 장난감을 양보했어요. 기록해 줘"
    record = lambda body: [("add_record", {"operation": "create", "child": "하늘이", "body": body})]  # noqa: E731
    [card] = ask(monkeypatch, record("오늘 동생한테 장난감을 양보했어요."), question=said)[1]
    assert card["steps"][0] == {"method": "POST", "path": "/api/v1/classrooms/class-1/records", "body": {
        "child_id": "kid-1", "body": "오늘 동생한테 장난감을 양보했어요.", "note_date": "2026-12-28", "once": True}}
    answer, cards, _ = ask(monkeypatch, record("동생에게 양보함"), record("동생에게 장난감 양보"), question=said)
    assert cards == [] and answer == "기록할 말을 그대로 다시 적어 주세요."
    answer, cards, _ = ask(monkeypatch, record("x"), kids=(), other=True)
    assert cards == [] and "지금 맡은 반에 없어요" in answer


@pytest.mark.parametrize("operation", ["edit", "delete"])
def test_existing_record_change_never_becomes_a_new_record(monkeypatch, operation):
    answer, cards, _ = ask(monkeypatch, [("add_record", {
        "operation": operation, "child": "하늘", "body": "친구와 함께 접었어요."})],
        question="[TEST] 하늘이 아까 쓴 관찰을 친구와 함께 접었어요.로 고쳐 줘")
    assert cards == []
    assert "AI로 고치거나 지울 수 없어요" in answer and "아이 화면" in answer
    assert "기록 남기기" in answer


def test_record_tool_distinguishes_creating_and_changing_in_its_contract():
    from app.modules.daily_records.offers import RecordOffers

    spec = RecordOffers(TODAY, "teacher", "[TEST]").specs()[0]
    assert all(op in spec["args"]["operation"] for op in ("create", "edit", "delete"))
    assert "기존" in spec["description"]


def test_record_without_an_operation_never_defaults_to_creating(monkeypatch):
    answer, cards, _ = ask(monkeypatch, [("add_record", {
        "child": "하늘", "body": "친구와 함께 접었어요."})],
        question="[TEST] 하늘이 아까 쓴 관찰을 친구와 함께 접었어요.로 고쳐 줘")
    assert cards == [] and "새로 남길 관찰" in answer


def test_busy_card_is_korean_time(monkeypatch):
    [card] = ask(monkeypatch, [("add_busy", {"date": "2026-12-29", "start": "14:00", "end": "15:30"})])[1]
    assert card["steps"][0]["body"] == {"start_at": "2026-12-29T14:00:00+09:00", "end_at": "2026-12-29T15:30:00+09:00",
                                        "kind": "other", "once": True}


def test_asking_only_still_answers_from_documents(monkeypatch):
    answer, cards, used = ask(monkeypatch, FIND, [])
    assert cards == [] and answer.startswith(staff_ask.NOT_FOUND) and "DOCUMENT" in used


def test_parent_side_input_to_the_ai_is_unchanged():
    """학부모 답변도 쓰는 gather예요. 제안 도구가 없으면 AI에 가는 글이 develop(345b4dd1b)과 글자까지 같아야 해요."""
    sent = []

    class Box:
        specs = lambda self: [{"name": "documents", "description": "[TEST]", "args": {}}]  # noqa: E731
        call = lambda self, name, args: [DOC]  # noqa: E731

    def reply(system, user):
        sent.append(user)
        return {"calls": [] if len(sent) > 1 else [{"tool": "documents", "args": {"query": "눈썰매"}}], "done": len(sent) > 1}

    assert gather("[TEST] 눈썰매 언제예요?", Box(), SimpleNamespace(json=reply), today=TODAY) == [DOC]
    assert sent[1] == (
        '{"question": "[TEST] 눈썰매 언제예요?", "asked_on": "2026-12-28(월)", "tools": [{"name": "documents", "description": "[TEST]", '
        '"args": {}}], "found": [{"tool": "documents", "args": {"query": "눈썰매"}, "count": 1, "items": [{"title": "[TEST] 1월 안내", '
        '"head": "1월 21일 눈썰매 체험"}]}], "round": 2, "untrusted_data_fields": ["question", "found"]}')
    assert "ref" not in json.loads(sent[1])["found"][0]["items"][0]


@pytest.mark.parametrize("role,scoped,allowed", [("teacher", False, False), ("teacher", True, True), ("director", False, True)])
def test_move_offer_uses_calendar_permission(monkeypatch, role, scoped, allowed):
    answer, cards, _ = ask(monkeypatch, LIST, [move(["e1"], "2026-12-17")], role=role, class_docs=("doc-1",) if scoped else ())
    assert bool(cards) is allowed
    if not allowed:
        assert answer == "원 전체 일정은 원장님이 고쳐요."


def test_teacher_confirms_an_unconfirmed_whole_school_event_by_words(monkeypatch):
    """아직 확인 전인 줄은 원 전체 자료여도 담임이 말로 고쳐 확인하는 카드를 받아요."""
    _, [card], _ = ask(monkeypatch, LIST, [move(["e5"], "2027-01-18")], role="teacher", class_docs=())
    assert card["kind"] == "event_add" and card["steps"][0]["body"]["date"] == "2027-01-18"
