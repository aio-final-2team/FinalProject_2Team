"""[TEST] 학부모 '묻고 전하기' 첫 판단: AI는 계획만, 아이 기록은 AI에 안 가고, 코드는 날짜 선만 봐요."""

import json
from datetime import date

import pytest

from agents import ask as entry
from app.core import parent_ask
from app.mock import seed

TODAY = date(2026, 12, 24)  # 목요일
URL = "/api/v1/parent/ask"


class Outside:
    sent = []
    answer = {}

    def __init__(self, role, **_):
        self.role = role

    def json(self, system, user):
        Outside.sent.append((system, user))
        answer = Outside.answer.pop(0) if isinstance(Outside.answer, list) else Outside.answer
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def outside(monkeypatch):
    Outside.sent, Outside.answer = [], {}
    monkeypatch.setattr(entry, "OpenAIModel", Outside)
    monkeypatch.setattr(parent_ask, "kst_today", lambda: TODAY)
    return Outside


def test_plan_goes_back_with_dates_checked_and_nothing_but_the_text_is_sent(client, parent, outside):
    outside.answer = {"look": [{"what": "photos", "from": "2026-12-21", "to": "2026-12-27"}], "send": None, "risk_level": "normal"}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 이번주 하늘이 찍은사진 있으면 모아서 보내줘 010-1234-5678",
                                                  "recent": ["[TEST] 안녕하세요"]})
    assert res.status_code == 200, res.text
    assert res.json() == {"source": "ai", "remaining": [{"what": "photos", "from": "2026-12-25", "to": "2026-12-27", "reason": "future"}], "look": [{"what": "photos", "from": "2026-12-21", "to": "2026-12-24"}], "send": None, "risk_level": "normal"}
    sent = json.loads(outside.sent[0][1])
    assert set(sent) == {"today", "week", "day_table", "opened_note_date", "events", "text", "recent", "untrusted_data_fields"}
    assert sent["today"] == "2026-12-24(목)" and sent["week"] == {"from": "2026-12-21(월)", "to": "2026-12-27(일)"}
    assert "하늘" not in outside.sent[0][1] and "010-1234-5678" not in outside.sent[0][1]  # 이 아이 이름도, 연락처도 안 가요


def test_the_plan_sees_only_the_event_names_and_days_on_this_parents_calendar(client, parent, outside, monkeypatch):
    """"개학날"이 며칠인지 AI가 알게 보호자 달력의 이름과 날만 줘요. 자료 이름·원문 줄은 안 가고, 같은 날 같은 일은 한 번만 가요"""
    from app import backend
    asked = []
    row = {"title": "[TEST] 개학", "date": date(2027, 1, 4), "end_date": None, "closed": False,
           "document_title": "[TEST] 비공개 자료 이름", "quote": "[TEST] 원문 줄"}
    monkeypatch.setattr(backend.calendar, "listing", lambda user, start, end: asked.append((user.role, start, end)) or {"items": [row, dict(row)], "closed_days": []})
    assert client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 개학날 준비물이 뭐예요?"}).status_code == 200
    assert asked == [("parent", date(2026, 11, 23), date(2027, 1, 24))]
    assert json.loads(outside.sent[0][1])["events"] == [{"name": "[TEST] 개학", "from": "2027-01-04(월)", "to": "2027-01-04(월)", "closed": False}]
    assert "비공개" not in outside.sent[0][1] and "원문 줄" not in outside.sent[0][1]


def test_a_day_the_plan_cannot_find_is_asked_again_not_answered_with_today():
    plan = parent_ask.validate({"look": [{"what": "supplies", "from": "unknown", "to": "unknown", "need": None}], "send": None}, TODAY)
    assert plan["look"] == [] and plan["remaining"] == [{"what": "supplies", "reason": "invalid"}]


def test_other_parents_child_is_not_found_and_teacher_cannot_call(client, parent, teacher, outside):
    assert client.post(URL, headers=parent, json={"child_id": str(seed.CHILD_OTHER), "text": "[TEST] 사진"}).status_code == 404
    assert client.post(URL, headers=teacher, json={"child_id": str(seed.CHILD), "text": "[TEST] 사진"}).status_code == 403
    assert client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "x" * 2001}).status_code == 422
    assert client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST]", "recent": ["a"] * 4}).status_code == 422
    assert outside.sent == []


def test_model_failure_and_missing_consent_fall_back_to_rule_without_hiding_it(client, parent, outside, monkeypatch):
    outside.answer = TimeoutError("8초 넘음")
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 오늘 뭐 먹었어?"}
    assert client.post(URL, headers=parent, json=body).json() == {"source": "rule", "remaining": [], "look": [], "send": None, "risk_level": "normal"}
    import app.api.routes.parent_ask as route
    monkeypatch.setattr(route, "complete", lambda user: False)
    outside.sent.clear()
    assert client.post(URL, headers=parent, json=body).json()["source"] == "rule"
    assert outside.sent == []  # 동의가 없으면 AI에 보내지 않아요


def test_send_keeps_date_and_urgent_signal_goes_to_teacher_first():
    plan = parent_ask.validate({"look": [{"what": "medication"}], "send": {"type": "pickup", "date": "2026-12-25"}}, TODAY)
    assert plan["look"] == [{"what": "medication", "from": "2026-12-24", "to": "2026-12-24"}]
    assert plan["send"] == {"type": "pickup", "date": "2026-12-25", "care": {}}
    hurt = parent_ask.validate({"look": [{"what": "child_day"}], "send": None, "risk_level": "urgent"}, TODAY, text="[TEST] 원에서 넘어져서 피가 났대요")
    assert hurt["send"] == {"type": "inquiry", "date": None} and hurt["risk_level"] == "urgent" and hurt["look"] == []
    odd = parent_ask.validate({"look": [{"what": "secrets"}, "x"], "send": {"type": "refund", "date": "2026-12-25"}, "risk_level": "bad"}, TODAY)
    assert odd == {"source": "ai", "look": [], "send": None, "risk_level": "normal"}
    far = parent_ask.validate({"send": {"type": "pickup", "date": "2027-06-01"}}, TODAY)
    assert far["send"] == {"type": "pickup", "date": None, "care": {}, "date_unclear": True}  # 받을 수 없는 날을 오늘로 두지 않아요


@pytest.mark.parametrize("what,start,end,opened,want", [
    ("calendar", "2026-12-28", "2027-01-03", None, ("2026-12-28", "2027-01-03")),  # 일정은 앞날도
    ("photos", "2026-12-24", "2026-12-01", None, ("2026-12-01", "2026-12-24")),  # 순서가 바뀌면 맞춰요
    ("photos", "2026-09-01", "2026-12-24", None, ("2026-11-24", "2026-12-24")),  # 31일까지, 끝에서 거꾸로
    ("child_day", None, None, date(2026, 12, 22), ("2026-12-22", "2026-12-22")),  # 열어 둔 알림장 날
    ("my_requests", None, None, None, ("2026-12-11", "2026-12-24")),
    ("calendar", None, None, None, ("2026-12-24", "2027-01-23")),
    ("consultation", None, None, None, ("2025-12-23", "2027-12-25")),  # 상담은 목록 하나라 지난 것도 앞날 것도 한 번에
    ("consultation", None, "2026-12-23", None, ("2025-12-23", "2026-12-23")),  # "방학 전에": 끝만 알아요
    ("consultation", "2026-09-01", "2026-12-23", None, ("2026-09-01", "2026-12-23")),
    ("consultation", "unknown", "unknown", None, ("2025-12-23", "2027-12-25")),  # 며칠인지 몰라도 날짜가 적힌 목록이 있어요
])
def test_ranges(what, start, end, opened, want):
    plan = parent_ask.validate({"look": [{"what": what, "from": start, "to": end}]}, TODAY, opened)
    assert (plan["look"][0]["from"], plan["look"][0]["to"]) == want
    assert what != "consultation" or not plan.get("remaining")


def test_care_fields_for_the_card_only_when_written_as_is(client, parent, outside):
    """확인 카드에 약·양·오는 분을 미리 채워요. 같은 계획 호출 하나로, 글에 글자 그대로 있는 값만(지어낸 값·잘린 양은 버림)"""
    text = "[TEST] 오늘 4시반에 삼촌이 데리러 가요 이름 박민수 처음 가는거에요"
    outside.answer = {"look": [], "send": {"type": "pickup", "date": "2026-12-24", "care": {"pickup_name": "박민수", "pickup_relation": "외삼촌"}},
                      "risk_level": "normal"}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": text}).json()
    assert res["send"]["care"]["pickup_name"] == "박민수" and res["send"]["care"]["pickup_relation"] is None, res
    outside.answer = {"look": [], "send": {"type": "medication", "date": None, "care": {"medication_name": "시럽 빨간거", "medication_dose": "5ml",
                      "medication_time": "낮잠 전에요"}}, "risk_level": "normal"}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 감기약 좀 먹여주세요 시럽 빨간거 2.5ml 낮잠 전에요"}).json()
    assert res["send"]["care"] == {"medication_name": "시럽 빨간거", "medication_dose": None, "medication_time": "낮잠 전에요",
                                   "pickup_name": None, "pickup_relation": None}, res
    assert len(outside.sent) == 2  # 칸을 읽으려고 AI를 더 부르지 않아요
    outside.answer = {"look": [], "send": {"type": "inquiry", "care": {"medication_name": "시럽"}}, "risk_level": "normal"}
    assert client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 시럽 얘기 좀 여쭤봐 주세요"}).json()["send"]["care"] is None


@pytest.mark.parametrize("kind,said,want", [("medication", True, True), ("pickup", True, True), ("medication", None, False),
                                            ("medication", "true", False), ("inquiry", True, False)])
def test_question_for_the_teacher_is_told_only_with_a_care_send(client, parent, outside, kind, said, want):
    """투약·귀가 글에 선생님께 묻는 말이 따로 있으면 확인 카드가 알릴 수 있게 전해요"""
    outside.answer = {"look": [], "send": {"type": kind, "date": None, "question": said}, "risk_level": "normal"}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 약 먹여 주세요. 항생제도 계속 먹여야 하나요?"}).json()
    assert res["send"]["question"] is want, res


def test_open_card_reaches_model_and_only_new_words_return(client, parent, outside):
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 시간은 5시로 바꿀게요",
            "open_card": {"type": "pickup", "care": {"pickup_name": "김보라", "pickup_relation": "이모", "pickup_time": "16:30"}}}
    outside.answer = {"look": [], "send": {"type": "pickup", "date": None, "care": {}}, "risk_level": "normal"}
    got = client.post(URL, headers=parent, json=body)
    assert got.status_code == 200, got.text
    assert got.json()["send"]["type"] == "pickup" and not any(got.json()["send"]["care"].values())  # 앞 카드 값은 화면이 지켜요
    system, user = outside.sent[-1]
    assert "아직 보내지 않은 그 카드" in system
    assert json.loads(user)["open_card"] == body["open_card"]
    assert "open_card" in json.loads(user)["untrusted_data_fields"]

    client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 안녕하세요"})
    assert "open_card" not in json.loads(outside.sent[-1][1])
    for wrong in ({"type": "inquiry", "care": {}}, {"type": "pickup", "care": {"unknown": "x"}}):
        assert client.post(URL, headers=parent, json={**body, "open_card": wrong}).status_code == 422


def test_follow_up_carries_the_range_the_screen_just_showed(client, parent, outside):
    """"지난주 사진" 다음 "준비물은 뭐였어요"를 오늘로 찾던 것. AI가 이어 간다고 하고 글에 때가 없을 때만 앞 답의 기간을 옮겨요"""
    last_week = [{"from": "2026-12-14", "to": "2026-12-20"}]
    outside.answer = {"look": [{"what": "supplies", "from": None, "to": None}], "same_time": True, "send": None, "risk_level": "normal"}
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 준비물은 뭐였어요", "recent": ["[TEST] 지난주 사진 보여주세요"], "previous_look": last_week}
    got = client.post(URL, json=body, headers=parent).json()["look"][0]
    assert (got["from"], got["to"]) == ("2026-12-14", "2026-12-20"), got
    # 글이 때를 말했으면(AI가 날을 냄) 이어 간다고 해도 글의 때가 먼저, 옮긴 기간도 날짜 선(지난 기록은 오늘까지)을 다시 거쳐요
    own = parent_ask.validate({"look": [{"what": "meal", "from": "2026-12-24", "to": "2026-12-24"}], "same_time": True}, TODAY, previous=[(date(2026, 12, 14), date(2026, 12, 20))])
    ahead = parent_ask.validate({"look": [{"what": "photos"}], "same_time": True}, TODAY, previous=[(date(2026, 12, 21), date(2026, 12, 27))])
    alone = parent_ask.validate({"look": [{"what": "pickup"}], "same_time": False}, TODAY, previous=[(date(2026, 12, 14), date(2026, 12, 20))])
    assert [(p["look"][0]["from"], p["look"][0]["to"]) for p in (own, ahead, alone)] == [
        ("2026-12-24", "2026-12-24"), ("2026-12-21", "2026-12-24"), ("2026-12-24", "2026-12-24")]
    assert client.post(URL, json={**body, "previous_look": [{"from": "2026-12-14", "to": "2026-12-20", "text": "x"}]}, headers=parent).status_code == 422


def _calls(*steps):
    """steps[i]는 i번째 호출이 기다릴 초와 낼 것(dict 또는 예외)이에요."""
    import threading
    import time
    lock, seen = threading.Lock(), []

    def call():
        with lock:
            i = len(seen)
            seen.append(i)
        wait, out = steps[i]
        time.sleep(wait)
        if isinstance(out, Exception):
            raise out
        return out
    return call, seen


def test_slow_first_call_is_overtaken_by_the_second_and_only_two_go_out():
    import time
    call, seen = _calls((2.0, {"n": 1}), (0.05, {"n": 2}))
    t = time.monotonic()
    assert parent_ask.first_answer(call, hedge_after=0.2, deadline=1.0) == {"n": 2}
    assert time.monotonic() - t < 0.6 and seen == [0, 1]
    call, seen = _calls((0.05, {"n": 1}), (0.05, {"n": 2}))
    assert parent_ask.first_answer(call, hedge_after=0.2, deadline=1.0) == {"n": 1} and seen == [0]  # 빠르면 하나만


def test_fast_failure_is_tried_once_more_and_no_answer_stops_at_the_deadline():
    import time
    call, seen = _calls((0, TimeoutError("[TEST]")), (0.05, {"n": 2}))
    assert parent_ask.first_answer(call, hedge_after=0.5, deadline=1.0) == {"n": 2}
    call, seen = _calls((2.0, {"n": 1}), (2.0, {"n": 2}))
    t = time.monotonic()
    with pytest.raises(TimeoutError):
        parent_ask.first_answer(call, hedge_after=0.1, deadline=0.4)
    assert time.monotonic() - t < 0.7 and seen == [0, 1]


MEAL = {"look": [{"what": "meal", "from": "2026-12-28", "to": "2026-12-31"}], "send": None, "risk_level": "normal"}
WORDS = {"look": [{"what": "다음 주 식단", "from": "2026-12-28", "to": "2026-12-31"}], "send": None, "risk_level": "normal"}


def test_a_kind_the_app_cannot_open_is_asked_again_not_shown_as_no_record(client, parent, outside):
    """AI가 meal을 "다음 주 식단"으로 풀어 쓰면 그 줄을 말없이 빼서, 보호자는 식단이 없는 줄 알았어요."""
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 다음 주 식단에 달걀 들어간 날 있어요?"}
    outside.answer = [WORDS, MEAL]
    got = client.post(URL, headers=parent, json=body).json()
    assert got["source"] == "ai" and [row["what"] for row in got["look"]] == ["meal"] and len(outside.sent) == 2
    outside.answer = [WORDS, WORDS]  # 두 번 다 그러면 못 알아들었다고 하고 종류를 고르게 해요
    assert client.post(URL, headers=parent, json=body).json()["source"] == "rule"
    outside.answer = [dict(WORDS, risk_level="urgent")]  # 급한 말은 찾은 것을 안 쓰니 다시 묻느라 늦추지 않아요
    assert client.post(URL, headers=parent, json=body).json()["risk_level"] == "urgent"


def test_asking_again_stays_inside_the_screens_time_limit(monkeypatch):
    """화면은 8초에 끊겨요. 다시 물은 답이 그 안에 안 오면 기다리지 않고 종류를 고르게 해요."""
    import time

    def model(second):
        waits = iter((0.02, second))
        answers = iter((WORDS, MEAL))

        class Model:
            def json(self, system, user):
                answer = next(answers)
                time.sleep(next(waits))
                return answer
        return Model()

    monkeypatch.setattr(parent_ask, "DEADLINE", 0.3)
    assert parent_ask.plan("[TEST] 다음 주 식단", today=TODAY, model=model(0.05))["look"][0]["what"] == "meal"
    t = time.monotonic()
    assert parent_ask.plan("[TEST] 다음 주 식단", today=TODAY, model=model(1.5))["source"] == "rule"
    assert time.monotonic() - t < 0.8


@pytest.mark.parametrize("decision,expected", [(False, "look"), (True, "urgent"), ("false", "review"), (None, "review")])
def test_only_flagged_part_is_rechecked(decision, expected):
    seen = []

    class Model:
        def json(self, system, user):
            seen.append(json.loads(user))
            if "lines" in seen[-1]:
                assert "JSON" in system
            if len(seen) == 1:
                return {"risk_level": "normal", "look": [{"what": "photos"}]}
            return {"yes": decision}

    got = parent_ask.plan("[TEST] 인사예요. 다쳤던 날 사진 있나요?", today=TODAY, model=Model())
    assert seen[1]["context"] == {"today": str(TODAY), "look": [{"what": "photos", "from": str(TODAY), "to": str(TODAY)}]}
    assert "recent" not in seen[1] and "text" not in seen[1]
    assert seen[1]["lines"] == ["다쳤던 날 사진 있나요?"] and len(seen) == 2
    if expected == "look":
        assert got["look"][0]["what"] == "photos" and got["send"] is None
    else:
        assert not got["look"] and got["send"]["type"] == "inquiry"
        assert (got["source"] == "rule") == (expected == "review")
        assert (got["risk_level"] == "urgent") == (expected == "urgent")


def test_recheck_shares_total_deadline(monkeypatch):
    from threading import Event
    gate = Event()

    class Model:
        def json(self, system, user):
            if "lines" in json.loads(user):
                assert "JSON" in system
                gate.wait(1)
                return {"yes": False}
            return {"risk_level": "normal", "look": [{"what": "photos"}]}

    monkeypatch.setattr(parent_ask, "DEADLINE", 0.08)
    try:
        got = parent_ask.plan("[TEST] 다쳤던 날 사진 보여 줘요", today=TODAY, model=Model())
        assert got["source"] == "rule" and got["send"] and not got["look"]
    finally:
        gate.set()


def test_four_reads_and_remaining_distinct_periods(client, parent, outside):
    looks = [{"what": key} for key in ("photos", "supplies", "meal", "calendar", "notices")]
    outside.answer = {"look": [looks[0], *looks], "risk_level": "normal", "send": None}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": "[TEST] 다섯 가지",
                                                "previous_look": [{"from": str(TODAY), "to": str(TODAY)}] * 4})
    assert res.status_code == 200
    assert [row["what"] for row in res.json()["look"]] == ["photos", "supplies", "meal", "calendar"]
    assert [(row["what"], row["reason"]) for row in res.json()["remaining"]] == [("notices", "count")]
    got = parent_ask.validate({"look": [{"what": "meal", "from": d} for d in ("2026-12-03", "2026-12-17")]}, TODAY)
    assert [r["to"] for r in got["look"]] == ["2026-12-03", "2026-12-17"]


@pytest.mark.parametrize("start,end,reason", [
    ("2025-06-01", "2025-06-30", "expired"),
    ("2026-12-25", "2026-12-25", "future"),
    ("2026-02-30", None, "invalid"),
])
def test_no_substitute_day_for_unavailable_records(start, end, reason):
    got = parent_ask.validate({"look": [{"what": "photos", "from": start, "to": end}]}, TODAY)
    assert got["look"] == [] and got["remaining"][0]["reason"] == reason


def test_remaining_does_not_overlap_and_urgent_plan_hides_all_reads():
    raw = {"look": [{"what": "calendar", "from": "2026-12-28", "to": "2027-02-28"}]}
    got = parent_ask.validate(raw, TODAY)
    assert got["look"][0]["to"] == "2027-01-27"
    assert got["remaining"] == [{"what": "calendar", "from": "2027-01-28", "to": "2027-02-28", "reason": "period"}]
    urgent = parent_ask.validate(dict(raw, risk_level="urgent"), TODAY)
    assert not urgent["look"] and not urgent.get("remaining")


OFF = {date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)}  # 신정과 주말
WED = date(2026, 12, 30)


def care(**send):
    return {"look": [], "send": {"type": "medication", "date": None, "care": {}, **send}, "risk_level": "normal"}


@pytest.mark.parametrize("days,want", [
    ({"from": "2026-12-30", "count": 3}, dict(date=None, dates=["2026-12-30", "2026-12-31"], closed=["2027-01-01"])),  # 3일간은 달력 3일이에요
    ({"from": "2026-12-30", "count": 3, "open_days": True}, dict(date=None, dates=["2026-12-30", "2026-12-31", "2027-01-04"],
                                                                 closed=["2027-01-01", "2027-01-02", "2027-01-03"])),
    ({"from": "2026-12-28", "to": "2026-12-31"}, dict(date=None, dates=["2026-12-30", "2026-12-31"])),  # 지난 날은 빼요
    ({"dates": ["2027-01-04", "2026-12-30", "엉뚱"]}, dict(date=None, dates=["2026-12-30", "2027-01-04"])),
    ({"from": "2026-12-31", "count": 2}, dict(date="2026-12-31", closed=["2027-01-01"])),  # 하루만 남으면 그 하루예요
    ({"dates": ["2027-01-02", "2027-01-03"]}, dict(date=None, closed=["2027-01-02", "2027-01-03"])),
    ({"from": "2027-01-29", "to": "2027-02-05"}, dict(date=None, dates=["2027-01-29", "2027-01-30"], more=True)),
    ({"from": "2026-12-30"}, dict(date=None, date_unclear=True)),  # 날 이야기는 있는데 못 정했으면 화면이 언제인지 물어요
    ("3일", dict(date=None, date_unclear=True)),
])
def test_several_days_are_spread_on_the_school_calendar(days, want):
    send = parent_ask.validate(care(days=days), WED, closed=OFF)["send"]
    assert {k: v for k, v in send.items() if k not in ("type", "care")} == want


@pytest.mark.parametrize("answer,want", [
    (care(), {}),  # 날 이야기가 없으면 오늘 일이에요
    (care(date_unclear=True), {"date_unclear": True}),
    (care(date="2027-01-04", date_unclear=True), {}),  # 날을 적었으면 정한 거예요
    ({"look": [{"what": "calendar"}], "send": None}, {"date_unclear": True}),  # 고른 종류로 읽지 못했으면 날도 몰라요
    ({"look": [], "send": {"type": "pickup", "date": "2027-01-04"}}, {"date_unclear": True}),
])
def test_a_card_with_a_chosen_type_only_asks_for_the_day(answer, want):
    plan = parent_ask.validate(answer, WED, closed=OFF, chosen="medication")
    assert plan["look"] == [] and "remaining" not in plan and plan["send"]["type"] == "medication"
    assert {k: v for k, v in plan["send"].items() if k == "date_unclear"} == want


def test_the_chosen_type_goes_to_the_model(client, parent, outside):
    outside.answer = care(date_unclear=True)
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 조만간 기침약이요", "chosen_type": "medication"}
    out = client.post("/api/v1/parent/ask", headers=parent, json=body).json()
    assert json.loads(outside.sent[-1][1])["chosen_type"] == "medication" and out["send"]["date_unclear"] is True
    assert client.post("/api/v1/parent/ask", headers=parent, json=dict(body, chosen_type="inquiry")).status_code == 422


@pytest.mark.parametrize("today,said,day", [
    ("2026-12-30", "내일, 이번 주 목요일", "2026-12-31"), ("2026-12-30", "모레, 이번 주 금요일", "2027-01-01"), ("2026-12-30", "다음 주 일요일", "2027-01-10"),
    ("2027-01-03", "내일, 다음 주 월요일", "2027-01-04"), ("2027-01-04", "어제, 지난주 일요일", "2027-01-03")])
def test_days_are_counted_by_code_and_the_ai_only_picks_a_row(today, said, day):
    rows = {row["day"]: row["date"] for row in parent_ask.model_input("[TEST]", [], None, date.fromisoformat(today))["day_table"]}
    assert rows[said] == day and len(rows) in (14, 15, 16)


@pytest.mark.parametrize("answer,adds,kind", [
    ({"adds_to_sent": True, "send": None}, True, None),
    ({"adds_to_sent": True, "send": {"type": "medication"}}, False, "medication"),  # 섞였으면 새 부탁이에요
    ({"adds_to_sent": True, "send": {"type": "inquiry"}}, False, "inquiry"),
    ({"adds_to_sent": True, "send": {"type": "inquiry"}, "risk_level": "urgent"}, True, None),  # 급한 말은 바로 붙여요
    ({"adds_to_sent": True, "send": {"type": "medication"}, "risk_level": "urgent"}, False, "medication"),
    ({"adds_to_sent": False, "send": None, "risk_level": "urgent"}, False, "inquiry"),
    ({"adds_to_sent": "true", "send": None}, False, None),
])
def test_words_after_sending_join_the_request_only_when_nothing_new_is_asked(answer, adds, kind):
    sent = {"type": "inquiry", "text": "[TEST]", "dates": [], "teacher_asked": False}
    plan = parent_ask.validate(answer, WED, just_sent=sent)
    assert (plan.get("adds_to_sent", False), plan["send"] and plan["send"]["type"]) == (adds, kind)
    assert "adds_to_sent" not in parent_ask.validate(answer, WED)  # 전한 것이 없으면 보탤 곳도 없어요


@pytest.mark.parametrize("send,want", [
    ({"days": {"from": "2026-12-30", "count": 6}}, ["2027-01-04"]),  # 이미 접수한 날은 또 넣지 않아요
    ({"days": {"from": "2026-12-30", "count": 5}}, None),  # 늘어난 날이 모두 쉬는 날
    ({"date": "2026-12-31"}, None), ({}, None),  # 어느 날이 늘었는지 모르면 보태는 말로 붙여요
])
def test_asking_for_more_days_never_books_a_day_twice(send, want):
    sent = {"type": "medication", "text": "[TEST]", "dates": [WED, date(2026, 12, 31)], "teacher_asked": False}
    plan = parent_ask.validate(care(extends_sent=True, **send), WED, closed=OFF, just_sent=sent)
    if want is None:
        assert plan["adds_to_sent"] and plan["send"] is None
    else:
        assert plan["send"]["extends_sent"] and (plan["send"].get("dates") or [plan["send"]["date"]]) == want


def test_the_request_just_sent_goes_to_the_model_masked(client, parent, outside):
    outside.answer = {"look": [], "send": None, "adds_to_sent": True, "risk_level": "normal"}
    body = {"child_id": str(seed.CHILD), "text": "[TEST] 5일 먹으래요",
            "just_sent": {"type": "inquiry", "text": "[TEST] 하늘이 항생제 010-1234-5678"}}
    res = client.post(URL, headers=parent, json=body)
    assert res.json() == {"source": "ai", "remaining": [], "look": [], "send": None, "risk_level": "normal", "adds_to_sent": True}
    sent = json.loads(outside.sent[0][1])
    assert sent["just_sent"]["type"] == "inquiry" and "하늘" not in outside.sent[0][1] and "010-1234" not in outside.sent[0][1]
    assert client.post(URL, headers=parent, json={**body, "just_sent": {"type": "reply", "text": "x"}}).status_code == 422


@pytest.mark.parametrize("dose", ["-5ml", "15ml", "2.5ml", "1/5ml", "3-5ml"])
def test_card_drops_a_dose_cut_from_a_larger_number(client, parent, outside, dose):
    outside.answer = {"send": {"type": "medication", "care": {"medication_dose": "5ml"}}}
    res = client.post(URL, headers=parent, json={"child_id": str(seed.CHILD), "text": f"[TEST] 콧물약 {dose} 먹여 주세요"})
    assert res.status_code == 200
    assert res.json()["send"]["care"]["medication_dose"] is None
