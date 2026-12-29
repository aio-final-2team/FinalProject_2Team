"""[TEST] 맞춰 보기 답은 원문에 그 값이 있고 두 날이 정말 다를 때만 받는다."""

from datetime import date

import pytest

from agents import doc_compare
from agents.llm import ModelError
from app.modules.documents import compare_check

START = date(2026, 12, 1)


def document(key, *lines, title="[TEST] 소식"):
    return dict(id=key, title=title, start=START, end=None, rooms=[], chunks=[(0, "\n".join(lines))])


def item(new, old, **more):
    new, old = ([dict(line=n, value=value) for n, value in side] for side in (new, old))
    return dict(what="재롱잔치", new=new, old=old, closed=False) | more


@pytest.fixture
def reply(monkeypatch):
    def answer(*conflicts, again=None):
        """again은 어긋난 칸을 알려 주고 다시 물었을 때의 답이다. 안 주면 같은 답을 되풀이한다."""
        asked = []

        def ask(site, prompt, data, about, *, model=None):
            asked.append(data.get("wrong_cells"))
            reply = conflicts if again is None or len(asked) == 1 else again
            if isinstance(reply, Exception):
                raise reply
            return {"conflicts": list(reply)}

        monkeypatch.setattr(doc_compare, "ask", ask)
        return asked

    return answer


@pytest.mark.parametrize("left,right,same", [
    ("12월 18일 금요일", "12/18(금)", True), ("2026-12-26(토) ~ 2027-01-03(일)", "12월 26일~1월 3일", True),
    ("2032-12-20", "2032년 12월 20일(월)", True), ("12월 18일", "12월 17일", False), ("12/18(금) 10:30", "12월 18일 11:00", False),
    ("37.5℃", "38℃", False), ("매주 수요일", "매주 목요일", False), ("오전 10시", "오전10시", True)])
def test_value_key_compares_dates_by_calendar_and_the_rest_by_letters(left, right, same):
    assert (compare_check.value_key(left, START) == compare_check.value_key(right, START)) is same


def shown(found):
    return [[(e["document_id"], e["line"], e["value"]) for side in ("new", "old") for e in one[side]] for one in found]


def test_a_difference_the_ai_cannot_copy_is_shown_as_the_whole_line_or_left_as_a_task(reply):
    new, old = document("new", "재롱잔치 12월 17일", "소풍 12월 18일"), document("old", "재롱잔치 12/18(금)", "소풍 12/18")
    # 줄 번호: 새 자료 0(제목)·1·2, 있던 자료 3(제목)·4·5
    good, right = item([[1, "12월 17일"]], [[4, "12/18(금)"]]), [("new", 1, "12월 17일"), ("old", 1, "12/18(금)")]
    for bad, more, lost in (
            (item([[2, "12월 18일"]], [[5, "12/18"]]), [], 0),  # 다르게 적었을 뿐 같은 날이다
            (item([[2, "18일 소풍"]], [[4, "12/18(금)"]]), [[("new", 2, "소풍 12월 18일"), ("old", 1, "12/18(금)")]], 0),
            (item([[2, "18일 소풍"]], [[4, "18일(금)"]]), [[("new", 2, "소풍 12월 18일"), ("old", 1, "재롱잔치 12/18(금)")]], 0),
            (item([[2, "12월 18일"]], [[99, "12/18"]]), [], 1), (item([[4, "12/18(금)"]], [[1, "12월 17일"]]), [], 1)):
        stats = {}
        reply(good, bad)
        found, skipped = compare_check.extract(new, [old], stats=stats)
        assert shown(found) == [right, *more] and (stats["lost"], skipped) == (lost, 0)


def test_the_kept_line_is_the_original_even_when_the_ai_saw_a_masked_one(reply):
    new, old = "재롱잔치 12월 17일, 하늘이 엄마 010-1234-5678", "재롱잔치 12월 18일"
    asked = compare_check.prepare(document("new", new), [document("old", old)], ["하늘"])[0]
    masked = asked[0]["new"]["lines"][1][1]
    assert "하늘" not in masked and "010" not in masked
    for value, kept in (("12월 17일", "12월 17일"), (masked, new)):  # 가린 글자째로 옮긴 값은 원문 줄로 바꾼다
        reply(item([[1, value]], [[3, "12월 18일"]]))
        found = compare_check.extract(document("new", new), [document("old", old)], ["하늘"])[0][0]["new"][0]
        assert (found["quote"], found["value"]) == (new, kept)


def test_a_misshapen_item_does_not_lose_the_others(reply):
    good = item([[1, "12월 17일"]], [[3, "12월 18일"]])
    args = document("new", "재롱잔치 12월 17일"), [document("old", "재롱잔치 12월 18일")]
    reply(good, dict(what="소풍"), item([], []))
    assert len(compare_check.extract(*args, stats=(stats := {}))[0]) == 1 and stats["lost"] > 0
    reply({key: value for key, value in good.items() if key != "closed"})
    assert compare_check.extract(*args)[0][0]["closed"] is True  # 쉬는 날인지 모르면 원장이 고른다
    reply(dict(what="소풍"))
    assert compare_check.extract(*args, stats=(stats := {})) == ([], 0) and stats["lost"] > 0
    assert reply() == [] and compare_check.extract(*args, stats=(stats := {})) == ([], 0) and stats["lost"] == 0


def test_wrong_cells_are_asked_once_more_and_never_silently_lost(reply):
    args = document("new", "재롱잔치 12월 17일", "소풍 3월 2일"), [document("old", "재롱잔치 12월 18일", "소풍 3월 3일")]
    good, moved = item([[1, "12월 17일"]], [[4, "12월 18일"]]), item([[1, "12월 7일"]], [[4, "12월 18일"]])
    trip = item([[2, "3월 2일"]], [[5, "3월 3일"]], what="소풍")
    # 다 맞으면 한 번만 묻는다
    asked = reply(good)
    assert len(compare_check.extract(*args)[0]) == 1 and asked == [None]
    # 원문과 다르게 옮긴 칸은 알려 주고 다시 받는다
    asked = reply(trip, moved, again=[trip, good])
    assert [x["what"] for x in compare_check.extract(*args)[0]] == ["소풍", "재롱잔치"]
    assert asked == [None, [["재롱잔치 · new", "new의 1번 줄에 이 값이 그대로 없다", "12월 7일"]]]
    # 두 번 다 못 옮겼거나, 고치지 않고 지웠거나, 두 번째가 끊겨도 그 줄을 보여 주며 묻는다
    line = [("new", 1, "재롱잔치 12월 17일"), ("old", 1, "12월 18일")]
    for again in ([trip, moved], [trip], [], ModelError("끊김")):
        reply(trip, moved, again=again)
        found, _ = compare_check.extract(*args, stats=(stats := {}))
        assert [x["what"] for x in found] == ["소풍", "재롱잔치"] and shown(found)[1] == line and stats["lost"] == 0


def test_long_documents_are_split_and_the_farthest_are_skipped():
    new = document("new", *["가" * 900] * 30)
    others = [document(str(n), *["나" * 900] * 30) for n in range(5)]
    payloads, index, skipped = compare_check.prepare(new, others)
    assert len(payloads) <= compare_check.MAX_CALLS and skipped > 0
    assert all(sum(len(line) for doc in (p["new"], *p["others"]) for _, line in doc["lines"]) <= compare_check.MAX_CHARS
               for p in payloads)
    seen = {n for p in payloads for doc in (p["new"], *p["others"]) for n, _ in doc["lines"]}
    assert {n for n, at in index.items() if at["document_id"] == "new"} <= seen
    assert "0" in {index[n]["document_id"] for n in seen} and "4" not in {index[n]["document_id"] for n in seen}
