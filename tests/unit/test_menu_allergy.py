"""[TEST] 번호로 알 수 있는 것은 코드가 맞추고, 알 수 없는 것만 사람에게 물어요."""

from contextlib import nullcontext
from datetime import date

import pytest

from app.api.schemas.views import OpenCheck
from app.modules.daily_notes import menu_allergy as allergy
from app.modules.documents import menu_questions as asks
from app.modules.documents.menu_book import DEFAULT_NAMES, select_day

DAY = date(2026, 12, 18)
ALL = tuple(DEFAULT_NAMES.values())
FEW = ("난류", "우유", "땅콩", "대두", "밀", "새우", "호두(견과류)")
KNOWN = {"달걀": (("난류",), False), "계란": (("난류",), False), "견과류": (("땅콩", "호두", "잣"), True),
         "키위": ((), True), "닭": (("닭고기",), False),
         ("달걀", "빵", "우유"): False, ("달걀", "사과", ""): False, ("새우", "사과", ""): False,
         ("달걀", "장조림", "대두, 쇠고기"): True, ("새우", "새우전", "밀"): True}  # 품목 잇기와, 이름을 읽은 답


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
    ("새우", "새우전", ["밀"], ALL, "ask"),  # 이름으로는 들었는데 번호가 빠졌어요
    ("달걀", "장조림", ["쇠고기", "대두"], ALL, "ask"),
    ("새우", "사과", [], ALL, "clear"),
    ("우유", "사과", [], ALL, "unread"),  # AI가 아직 이름을 못 읽었으면 조용히 넘기지 않아요
    ("달걀", "빵", ["밀"], ALL, "unread"),  # 번호가 바뀌면 새로 읽어요
    ("모르는말", "빵", ["우유"], ALL, "ask"),  # 이어 두지 못한 품목
])
def test_numbers_decide_and_only_what_they_cannot_tell_is_asked(item, dish, labels, listed, expected):
    kind, label = asks.verdict(item, dish, labels, listed, KNOWN)
    assert kind == expected and (kind != "ask" or label in {"장조림": ("난류",), "새우전": ("새우",)}.get(dish, (None,)))


def test_an_item_is_linked_with_only_the_word_and_strict_shape():
    model = Model({"names": ["난류"], "beyond": False})
    assert asks.link("달걀", model=model) == ({"난류"}, False)
    assert len(model.seen) == 1 and "달걀" in model.seen[0]
    for wrong in ({"names": ["계란"]}, {"names": []}, {"beyond": 0}, {"names": "난류"}, {"names": list(ALL)}):
        with pytest.raises(ValueError):
            asks.link("달걀", model=Model({"names": ["난류"], "beyond": False} | wrong))
    assert asks.to_link([("달걀", "빵", ("우유", None), ("호두(견과류)", "계란")), ("우유", "빵", (), ())]) == {"달걀", "계란"}


def test_food_names_are_read_with_their_marks_and_strict_shape():
    foods, good = [("장조림", "대두, 쇠고기"), ("쌀밥", "")], [{"food": 0, "items": ["난류"]}, {"food": 1, "items": []}]
    model = Model({"foods": good})
    assert asks.doubt(["난류"], foods, model=model) == {foods[0]: {"난류"}, foods[1]: set()}
    assert len(model.seen) == 1 and "대두, 쇠고기" in model.seen[0]
    for wrong in ([], [good[0], *good], [good[0] | {"items": ["새우"]}, good[1]], [good[0] | {"food": 2}, good[1]],
                  [good[0] | {"items": None}, good[1]], ["난류", good[1]]):  # 어긋난 음식만 한 번 더 묻고, 그래도 어긋나면 빠져요
        model = Model({"foods": wrong})
        assert asks.doubt(["난류"], foods, model=model) == {foods[1]: set() for _ in wrong}
        assert len(model.seen) == 2 and "장조림" in model.seen[1] and ("쌀밥" in model.seen[1]) == (not wrong)
    assert asks.doubt(["난류"], foods, model=Model({"foods": None})) == {}


@pytest.fixture
def kept(monkeypatch):
    """DB 대신 여기에 남겨요."""
    store = {}
    monkeypatch.setattr(asks, "transaction", nullcontext)
    monkeypatch.setattr(asks, "_known", lambda conn, pairs: dict(store))
    monkeypatch.setattr(asks, "_keep", lambda links, reads: store.update({**links, **reads}))
    return store


def test_separate_answers_are_joined_and_never_asked_again(monkeypatch, kept):
    rows = {("견과류", "강정", ("밀",), FEW), ("난류", "장조림", ("쇠고기",), ALL), ("난류", "쌀밥", (), ALL), ("난류", "빵", ("난류",), ALL)}
    links = [({"호두"}, True), ({"땅콩"}, False), ({"잣"}, False)]
    reads = [{("장조림", "쇠고기"): picks, ("쌀밥", ""): set()} for picks in (set(), {"난류"})]
    monkeypatch.setattr(asks, "link", lambda word, model: links.pop())
    monkeypatch.setattr(asks, "doubt", lambda items, foods, model: reads.pop()
                        if (items, foods) == (["난류"], [("쌀밥", ""), ("장조림", "쇠고기")]) else 1 / 0)  # 번호로 가린 음식은 안 보내요
    found = asks.learn(rows)
    assert found == kept == {"견과류": (("땅콩", "호두", "잣"), True),
                             ("난류", "장조림", "쇠고기"): True, ("난류", "쌀밥", ""): False}
    assert not links and not reads and asks.learn(rows) == found


@pytest.mark.parametrize("second", [{}, None])
def test_one_failed_answer_keeps_nothing_and_leaves_the_food_to_a_person(monkeypatch, kept, second):
    row, answers = ("난류", "쌀밥", (), ALL), [second, {("쌀밥", ""): set()}]  # 둘째 읽기에서 음식이 빠지거나 부르기에 실패해요
    monkeypatch.setattr(asks, "doubt", lambda *args, **options: 1 / 0 if (found := answers.pop()) is None else found)
    assert asks.learn({row}) == kept == {} and asks.verdict(*row, {})[0] == "unread"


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
    found = allergy.checks(inputs, KNOWN, inputs)
    assert set(found) == ({"first", "second"} if expected else set())
    assert len({check["id"] for check in found.values()}) == len(found)
    assert all(check["problem"].endswith(expected) and OpenCheck.model_validate(check).kind == "sensitive"
               for check in found.values())


def test_changed_menu_or_failed_link_is_left_to_the_teacher(monkeypatch):
    before = {"id": ((pair("달걀", "빵", [(2, "우유")]),), "")}
    assert "바뀌었어요" in allergy.checks(before, KNOWN, {"id": ((pair("달걀", "국수"),), "")})["id"]["problem"]
    assert not allergy.checks(before, KNOWN, {})

    def broken(*args, **kwargs):
        raise TimeoutError()
    monkeypatch.setattr(allergy.documents, "learn_allergies", broken)
    assert allergy.compare(before) == {} and allergy.compare({"id": ((), "품목 확인 필요")}) == {}
    assert allergy.LOOKUP_ERROR in allergy.checks(before, {}, before)["id"]["problem"]


def test_names_and_contacts_are_never_compared():
    assert not asks.safe("별빛반", ["별빛반"]) and not asks.safe("새봄", ["새봄"]) and not asks.safe("010-1234-1234", [])


def test_a_meal_without_any_number_says_nothing_about_ingredients():
    bare, marked = dict(numbers=[]), dict(numbers=[2])
    assert asks.listed(dict(listed={"우유": "2", "난류": "1"}, dishes=[bare, marked])) == ("난류", "우유")
    assert asks.listed(dict(listed={"우유": "2"}, dishes=[bare])) == ()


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
        return set(select_day(list(rows), DAY)[0][0]["listed"])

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
