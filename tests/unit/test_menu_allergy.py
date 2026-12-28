"""[TEST] 식단과 메모 품목만 보내고 모르는 결과는 확인을 남겨요."""

import json
from datetime import date

import pytest

from app.api.schemas.views import OpenCheck
from app.modules.daily_notes import menu_allergy as allergy
from app.modules.documents.menu_book import select_day


class Model:
    def __init__(self, answers):
        self.seen = []
        self.answers = answers

    def json(self, system, user):
        self.seen.append(json.loads(user))
        if isinstance(self.answers, Exception):
            raise self.answers
        return {"answers": self.answers}


DAY = date(2026, 12, 18)
PAIR = ("점심", "새우", "해물파전", ("밀",), "없음")
INPUTS = {"first": ((PAIR,), ""), "second": ((PAIR,), "")}


def test_only_items_and_dish_go_once_and_each_child_has_an_independent_check():
    model = Model([True])
    found = allergy.checks(INPUTS, allergy.compare(INPUTS, model=model), INPUTS)
    assert model.seen == [{"pairs": [["새우", "해물파전", ["밀"], "없음"]]}]
    assert set(found) == {"first", "second"}
    assert len({r["id"] for r in found.values()}) == 2
    assert all("해물파전" in row["problem"] and OpenCheck.model_validate(row).kind == "sensitive"
               for row in found.values())


@pytest.mark.parametrize("failure", [TimeoutError(), [], [False, True], [0], ["아니요"], None])
def test_bad_result_requires_manual_check(failure):
    result = allergy.compare(INPUTS, model=Model(failure))
    assert all("직접 확인" in c["problem"] for c in allergy.checks(INPUTS, result, INPUTS).values())


def meals_of(*pairs):
    return {"id": (tuple(("점심", *pair) for pair in pairs), "")}


def test_item_equal_to_label_or_dish_is_flagged_without_asking():
    """번호 풀이나 음식 이름이 품목과 통째로 같으면 원 자료가 알려 준 것이라 AI가 뒤집지 못해요."""
    pairs = [("게", "볶음밥", ("대두", "게"), "있음"), ("닭고기", "닭 고기", (), "있음"), ("귤", "귤", (), "없음")]
    model = Model([])
    assert allergy.compare(meals_of(*pairs), model=model) == dict.fromkeys(pairs, True) and not model.seen


def test_overlapping_letters_need_two_noes():
    """품목 글자가 들어 있는데 AI가 아니라고 하면 그 짝만 한 번 더 물어요. 그때도 답을 못 받으면 담임이 확인해요."""
    overlap, other = ("무", "무지개떡", (), "없음"), ("무", "쌀밥", (), "없음")

    class Turns(Model):
        def json(self, system, user):
            self.seen.append(json.loads(user))
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return {"answers": answer}

    inputs = meals_of(overlap, other)
    for second, expected, shown in ([True], True, "성분이 있는지"), ([False], False, None), (TimeoutError(), None, "마치지 못했어요"):
        model, stats = Turns([[False, False], second]), {}
        found = allergy.compare(inputs, model=model, stats=stats)
        assert found == {overlap: expected, other: False} and stats["rechecked"] == [[overlap, expected]]
        assert model.seen[1] == {"pairs": [["무", "무지개떡", [], "없음"]], "same_letters": True}
        assert len(stats["errors"]) == int(expected is None)
        problem = allergy.checks(inputs, found, inputs)
        assert shown in problem["id"]["problem"] if shown else not problem
    model = Turns([[True, False]])
    assert allergy.compare(inputs, model=model)[overlap] and len(model.seen) == 1


def test_overlap_alone_does_not_flag_and_no_result_reuse_after_change():
    inputs = {"id": ((("오후 간식", "콩", "땅콩조림", ("땅콩",), "없음"),), "")}
    answers = allergy.compare(inputs, model=Model([False]))
    assert not allergy.checks(inputs, answers, inputs)
    assert not allergy.checks(inputs, answers, {})
    changed = {"id": ((PAIR,), "")}
    assert "바뀌었어요" in allergy.checks(inputs, answers, changed)["id"]["problem"]


def test_unknown_items_or_unread_day_do_not_trigger_call():
    inputs = {"id": ((), "품목 확인 필요")}
    model = Model([])
    assert allergy.checks(inputs, allergy.compare(inputs, model=model), inputs)
    assert not model.seen
    assert not allergy._safe("별빛반", ["별빛반"])
    assert not allergy._safe("새봄", ["새봄"])
    assert not allergy._safe("010-1234-1234", [])


def meal(legend, dish="백김치", meal="점심", scoped=False, status="pending"):
    return dict(legend=legend, evidence={}, day=DAY, status=status, scoped=scoped, meal=meal,
                dishes=[dict(name=dish, marks="⑨", numbers=[9])], document_id=1, title="[TEST] 자료")


def test_own_legend_precedes_separate_guide_and_unknown_never_becomes_a_default():
    guide = dict(day=None, status="pending", effective_from=None, effective_to=None,
                 legend={"9": "땅콩"}, evidence={"standalone": True})
    for own, expected in [({}, "땅콩"), ({"9": "호두"}, "호두"), ({"9": None}, None)]:
        found, missing = select_day([meal(own), guide], DAY)
        dish = found[0]["dishes"][0]
        assert not missing and dish["names"]["9"] == expected
        assert dish["uncertain"] == (expected is None)


def test_foods_named_in_the_legend_are_the_only_ones_a_missing_number_speaks_for():
    """번호가 없다는 것은 그 식품이 번호 풀이에 올라 있을 때만 뜻이 있어요."""
    guide = dict(day=None, status="pending", effective_from=None, effective_to=None,
                 legend={"9": "땅콩", "5": "대두"}, evidence={"standalone": True})
    listed = lambda *rows: select_day(list(rows), DAY)[0][0]["listed"]
    assert {"새우", "잣"} <= listed(meal({})) and "키위" not in listed(meal({}))  # 풀이가 없으면 기본 19가지
    assert listed(meal({"9": "호두"})) == {"호두"} and listed(meal({"9": "호두"}), guide) == {"호두", "대두"}
    other = dict(guide, legend={"9": "호두", "5": "대두"})
    assert listed(meal({"9": "호두"}), guide, other) == {"호두", "대두"}
    unread = dict(meal({}), evidence={"legend_unread": True})
    assert listed(unread) == set() and listed(unread, guide) == {"땅콩", "대두"}


def test_same_day_same_meal_collision_keeps_other_meals():
    snack = meal({}, "죽", "오전 간식")
    first, other = meal({}), meal({}, "새우죽")
    assert select_day([], DAY) == ([], ["점심"])
    meals, missing = select_day([snack, first, other], DAY)
    assert [m["meal"] for m in meals] == ["오전 간식"] and missing == ["점심"]
    assert len(select_day([first, first], DAY)[0]) == 1
    assert select_day([meal({}, scoped=True), other], DAY)[0][0]["dishes"][0]["name"] == "백김치"
    assert select_day([meal({}, status="unread")], DAY) == ([], ["점심"])
