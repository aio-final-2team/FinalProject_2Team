"""상대 날짜 계산과 검사 입력·메모 누락 흐름."""

from agents.dates import date_facts
from agents.graphs.daily_note import draft_daily_notes


class Script:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.users = []
        self.systems = []

    def json(self, system, user):
        import json

        self.systems.append(system)
        self.users.append(json.loads(user))
        return self.answers.pop(0)


def payload(memo="앞치마 내일"):
    return {"note_date": "2026-11-19", "activities": "11/27 김장 체험", "supplies": "11월 27일 앞치마",
            "children": [{"child_id": "a", "display_name": "라온", "memo": memo, "requests": []}]}


def test_date_facts_cross_month_week_and_weekday():
    facts = date_facts("2026-11-30", "내일 체육복, 다음 주 월요일 견학", ["모레 도시락"],
                       "12/7 견학", "12월 2일 준비")
    assert "메모 '내일' = 2026-12-01(화)" in facts
    assert "메모 '다음 주 월요일' = 2026-12-07(월)" in facts
    assert "초안 '모레' = 2026-12-02(수)" in facts
    assert any("2026-12-07(월)" in fact and "견학" in fact for fact in facts)
    assert date_facts("2026-11-30", "체육복", ["도시락"], "12/7 견학", "") == []


def test_review_receives_memo_and_draft_date_facts():
    writer = Script({"child": "앞치마는 내일이에요.", "requests": []})
    checker = Script({"checks": []})
    draft_daily_notes(payload(), writer, checker, workers=1)
    review = checker.users[0]
    assert review["child_memo"] == "앞치마 내일"
    assert any("메모 '내일' = 2026-11-20(금)" in fact for fact in review["date_facts"])
    assert any("초안 '내일' = 2026-11-20(금)" in fact for fact in review["date_facts"])
    assert any("2026-11-27(금)" in fact for fact in review["date_facts"])


def test_writer_receives_memo_date_facts_and_general_instruction():
    writer = Script({"child": "준비물을 챙겨 주세요.", "requests": []})
    checker = Script({"checks": []})
    draft_daily_notes(payload(), writer, checker, workers=1)
    first = writer.users[0]
    assert first["child_memo"] == "앞치마 내일"
    assert any("메모 '내일' = 2026-11-20(금)" in fact for fact in first["date_facts"])
    assert any("2026-11-27(금)" in fact for fact in first["date_facts"])
    assert not any(fact.startswith("초안") for fact in first["date_facts"])
    assert "준비물·챙길 것은 빠뜨리지 말고 child 줄에 쓴다" in writer.systems[0]
    assert "날짜를 단정하지 말고 챙길 것만 쓴다" in writer.systems[0]
    assert "날짜가 같거나 비교할 일정이 없으면" in writer.systems[0]


def test_sensitive_on_missing_memo_still_returns_to_writer():
    writer = Script({"child": None, "requests": []}, {"child": "앞치마는 내일이에요.", "requests": []})
    checker = Script({"checks": [{"item_key": "child", "kind": "sensitive", "problem": "메모가 반영되지 않았어요."}]},
                     {"checks": []})
    [note] = draft_daily_notes(payload(), writer, checker, workers=1)
    assert len(writer.users) == 2
    assert writer.users[1]["review_issues"][0]["kind"] == "memo_left_out"
    assert note["trace"][1]["memo_left_out"] is True
    assert note["trace"][2]["step"] == "return"
    assert any("메모 '내일'" in fact for fact in checker.users[0]["date_facts"])
