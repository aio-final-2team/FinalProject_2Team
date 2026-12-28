"""[TEST] 번호로 알 수 있는 것은 코드가 맞추고, 알 수 없는 것만 사람에게 물어요."""

from datetime import date

import pytest

from app.api.schemas.views import OpenCheck
from app.modules.daily_notes import menu_allergy as allergy
from app.modules.documents import menu_questions as asks
from app.modules.documents.menu_book import DEFAULT_NAMES, select_day

DAY = date(2026, 12, 18)
ALL = tuple(DEFAULT_NAMES.values())
FEW = ("난류", "우유", "땅콩", "대두", "밀", "새우", "호두(견과류)")
LINKED = {"달걀": (("난류",), False, ("달걀", "계란")), "계란": (("난류",), False, ("계란",)), "난류": (("난류",), False, ("계란",)),
          "견과류": (("땅콩", "호두", "잣"), True, ("견과",)), "호두": (("호두",), False, ("호두",)), "새우": (("새우",), False, ()),
          "키위": ((), True, ("키위",)), "닭": (("닭고기",), False, ("닭", "치킨"))}


class Model:
    """받은 물음을 적어 두고 정한 답을 줘요."""

    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def json(self, system, user):
        self.seen.append(user)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize("item,dish,labels,listed,expected", [
    ("달걀", "빵", ["난류"], ALL, "mark"),  # 다른 말로 불러도 이어 둔 이름의 번호가 있으면 알려요
    ("난류", "빵", ["계란"], ("계란", "우유"), "mark"),  # 자료가 풀이를 다르게 적었을 때도 같아요
    ("호두", "강정", ["호두(견과류)"], FEW, "mark"),
    ("견과류", "강정", ["호두"], ALL, "mark"),
    ("귤", "귤", [], ALL, "mark"),  # 음식 이름이 품목과 통째로 같으면 번호가 없어도 알려요
    ("달걀", "빵", ["우유"], ALL, "clear"),
    ("달걀", "사과", [], ALL, "clear"),  # 같은 끼니의 다른 음식에 번호가 있으면 이 음식은 없는 거예요
    ("키위", "과일화채", ["우유"], ALL, "ask"),  # 19가지 밖이라 번호가 없어요
    ("견과류", "강정", ["밀"], ALL, "ask"),  # 땅콩·호두는 번호로 알아도 아몬드는 몰라요
    ("달걀", "빵", [], (), "ask"),  # 끼니에 번호가 하나도 없거나 풀이를 못 읽었어요
    ("달걀", "빵", [None], ALL, "ask"),  # 번호의 뜻을 몰라요
    ("닭", "찜닭", ["대두", "밀"], FEW, "ask"),  # 자료의 풀이에 닭고기가 없어요
    ("새우", "새우전", ["밀"], ALL, "ask"),  # 이름에 있는데 번호가 빠졌어요
    ("닭", "치킨 너겟", ["밀"], ALL, "ask"),  # 다르게 부르는 말로 있어도 물어요
    ("새우", "사과", [], ALL, "clear"),
    ("우유", "사과", [], ALL, "ask"),  # 기본 이름이어도 부르는 말을 아직 모르면 물어요
    ("모르는말", "빵", ["우유"], ALL, "ask"),  # 이어 두지 못한 품목
])
def test_numbers_decide_and_only_what_they_cannot_tell_is_asked(item, dish, labels, listed, expected):
    assert asks.verdict(item, dish, labels, listed, LINKED)[0] == expected


def test_item_words_are_linked_with_only_the_word_and_strict_shape():
    model = Model({"names": ["난류"], "beyond": False, "words": ["계란", "달걀 말이", "계란"]})
    assert asks.link("달걀", model=model) == (("난류",), False, ("계란", "달걀말이"))
    assert len(model.seen) == 1 and "달걀" in model.seen[0]
    good = {"names": ["난류"], "beyond": False, "words": []}
    for wrong in ({"names": ["계란"]}, {"names": []}, {"beyond": 0}, {"names": "난류"}, {"words": "계란"}, {"words": [""]}):
        with pytest.raises(ValueError):
            asks.link("달걀", model=Model(good | wrong))
    assert asks.to_link(["달걀", "우유"], ["우유", "호두(견과류)", "계란", None]) == {"달걀", "우유", "계란"}


def test_suggestion_only_picks_from_the_given_foods():
    foods = ["과일화채", "쌀밥"]
    assert asks.suggest("키위", foods, model=Model({"picks": [0, 0]})) == ["과일화채"]
    for wrong in ({"picks": [2]}, {"picks": ["과일화채"]}, {"picks": [True]}, {}):
        with pytest.raises(ValueError):
            asks.suggest("키위", foods, model=Model(wrong))


def pair(item, dish, labels=(), listed=ALL, answer=None):
    return allergy.Pair("점심", item, dish, tuple(labels), listed, answer)


@pytest.mark.parametrize("row,expected", [
    (pair("달걀", "빵", [(1, "난류")]), "점심 ‘빵’에 ①난류 표시가 있어요. 먹었는지 확인해 주세요."),
    (pair("귤", "귤"), "점심에 ‘귤’ 음식이 있어요. 먹었는지 확인해 주세요."),
    (pair("달걀", "빵", [(2, "우유")]), None),
    (pair("키위", "과일화채", answer="yes"), "점심 ‘과일화채’에 키위 재료가 들어가요. 먹었는지 확인해 주세요."),
    (pair("키위", "과일화채", answer="no"), None),
    (pair("키위", "과일화채", answer="unknown"), allergy.LOOKUP_ERROR),
    (pair("키위", "과일화채"), allergy.LOOKUP_ERROR)])
def test_day_check_uses_numbers_first_then_the_uploaders_answer(row, expected):
    inputs = {"first": ((row,), ""), "second": ((row,), "")}
    found = allergy.checks(inputs, LINKED, inputs)
    assert set(found) == ({"first", "second"} if expected else set())
    assert len({check["id"] for check in found.values()}) == len(found)
    assert all(check["problem"].endswith(expected) and OpenCheck.model_validate(check).kind == "sensitive"
               for check in found.values())


def test_changed_menu_or_failed_link_is_left_to_the_teacher(monkeypatch):
    before = {"id": ((pair("달걀", "빵", [(2, "우유")]),), "")}
    assert "바뀌었어요" in allergy.checks(before, LINKED, {"id": ((pair("달걀", "국수"),), "")})["id"]["problem"]
    assert not allergy.checks(before, LINKED, {})

    def broken(*args, **kwargs):
        raise TimeoutError()
    monkeypatch.setattr(allergy.documents, "allergy_links", broken)
    assert allergy.compare(before) == {} and allergy.compare({"id": ((), "품목 확인 필요")}) == {}
    assert allergy.LOOKUP_ERROR in allergy.checks(before, {}, before)["id"]["problem"]


def test_names_and_contacts_are_never_compared():
    assert not asks.safe("별빛반", ["별빛반"]) and not asks.safe("새봄", ["새봄"]) and not asks.safe("010-1234-1234", [])


def test_a_meal_without_any_number_says_nothing_about_ingredients():
    bare, marked = dict(numbers=[]), dict(numbers=[2])
    assert asks.listed(dict(listed={"우유", "난류"}, dishes=[bare, marked])) == ("난류", "우유")
    assert asks.listed(dict(listed={"우유", "난류"}, dishes=[bare])) == ()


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

    def listed(*rows):
        return select_day(list(rows), DAY)[0][0]["listed"]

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
