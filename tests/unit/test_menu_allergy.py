"""식단과 알레르기 메모 맞추기: 걸리는 날은 놓치지 않고, 안 걸리는 날은 띄우지 않아요."""

from datetime import date

import pytest

from app.api.schemas.views import OpenCheck
from app.modules.daily_notes.menu_allergy import ITEMS, check, day_meals, matches

DAY = date(2026, 12, 23)
LEGEND = "알레르기 유발 식품 번호: ①난류 ②우유 ⑤대두 ⑥밀 ⑨새우 ⑬땅콩 ⑭호두(견과류)"
OFFICIAL = ("난류 우유 메밀 땅콩 대두 밀 고등어 게 새우 돼지고기 복숭아 토마토 아황산류 호두 닭고기 쇠고기 오징어 조개류 잣").split()


def hit(memo, lunch, legend=""):
    body = f"| 날짜 | 점심 |\n| --- | --- |\n| 12-22(화) | 달걀말이① |\n| 12-23(수) | {lunch} |\n{legend}"
    return {name for _, _, names in matches([memo], day_meals(body, DAY)) for name in names}


@pytest.mark.parametrize("number,item", list(enumerate(OFFICIAL, 1)))
def test_every_official_item_matches_by_number_and_by_name(number, item):
    mark = chr(0x245F + number)
    assert hit(f"{item} 알레르기가 있어요.", f"쌀밥, 특식{mark}") == {ITEMS[number][0]}
    assert hit(f"{item} 알레르기가 있어요.", f"쌀밥, 특식({number}.)") == {ITEMS[number][0]}
    assert hit(f"{item} 알레르기가 있어요.", f"{item} 요리") == {ITEMS[number][0]}
    assert not hit(f"{item} 알레르기가 있어요.", f"쌀밥, 특식{chr(0x245F + number % 19 + 1)}")


@pytest.mark.parametrize("memo,lunch", [
    ("계란 알레르기가 있어요", "달걀말이"), ("달걀 알러지", "계란국"), ("난류를 못 먹어요", "메추리알조림"), ("콩 알레르기", "된장국⑤"),
    ("소고기 알레르기", "특식⑯"), ("유제품 알레르기", "치즈②"), ("아이는 게 알레르기가 있어요", "게살수프"), ("새우와 게를 못 먹어요", "꽃게탕"),
    ("견과류 알레르기", "멸치호두볶음"), ("견과류 알레르기", "아몬드볶음"), ("갑각류 알레르기", "해물탕⑧"), ("복숭아 알레르기", "복숭아"),
    ("키위를 먹으면 입이 부어요", "골드키위"), ("귤 알레르기", "귤"), ("달걀, 우유, 땅콩 알레르기", "땅콩조림"),
    ("달걀 알레르기는 이제 없어요", "달걀말이①"), ("달걀은 대체식으로 주세요", "동그랑땡(1.6.10.)")])
def test_same_words_groups_and_plain_mentions_are_caught(memo, lunch):
    assert hit(memo, lunch)


@pytest.mark.parametrize("memo,lunch", [
    ("밀 알레르기", "밀감, 메밀국수③"), ("게 알레르기", "번개탕, 김치찌개"), ("우유는 안 돼요. 못 먹는 게 많아요", "게살수프"),
    ("배 알레르기", "배추김치"), ("우유를 마시면 배가 아파요", "배"), ("잣 알레르기", "감잣국"), ("콩 알레르기", "땅콩조림, 완두콩밥"),
    ("땅콩 알레르기", "콩나물국⑤"), ("굴 알레르기", "굴비구이"), ("배추 알레르기", "양배추샐러드"),
    ("우리 아이는 달걀 알레르기가 있어요", "우리밀빵⑥, 아이스크림②"), ("여러 가지 견과류 알레르기", "가지볶음"),
    ("우유 대신 두유를 주세요", "된장국⑤"), ("달걀, 우유, 땅콩 알레르기", "쌀밥, 미역국, 배추김치")])
def test_partial_names_and_other_foods_stay_quiet(memo, lunch):
    assert not hit(memo, lunch)


def test_menu_legend_goes_before_the_official_number():
    assert hit("땅콩 알레르기", "조림⑬", LEGEND) == {"땅콩"} and hit("땅콩 알레르기", "조림④") == {"땅콩"}
    assert not hit("아황산류 알레르기", "조림⑬", LEGEND) and hit("아황산류 알레르기", "조림⑬") == {"아황산류"}


def test_only_that_days_row_is_read_and_missing_day_is_empty():
    body = f"## 식단\n| 날짜 | 점심 | 오후 간식 |\n| --- | --- | --- |\n| 12-22(화) | 달걀말이① | 떡 |\n{LEGEND}"
    assert day_meals(body, date(2026, 12, 22)) == [("점심", "달걀말이", {1}), ("오후 간식", "떡", set())]
    assert day_meals(body, DAY) == [] and day_meals(LEGEND, DAY) == []
    for label in ("12월 23일(수)", "2026-12-23", "12.23"):
        assert day_meals(f"| 날짜 | 점심 |\n| {label} | 우유② |", DAY) == [("점심", "우유", {2})]
    assert day_meals("| 요일 | 오전 간식 |\n| --- | --- |\n| 화 | 우유② |\n| 수 | 두유⑤, 떡 |", DAY) == [
        ("오전 간식", "두유", {5}), ("오전 간식", "떡", set())]


def test_foods_share_one_check_that_fits_the_api_shape():
    meals = [("점심", "달걀말이", {1}), ("점심", "김치", set()), ("오후 간식", "우유", {2})]
    found = check(["달걀이랑 우유 알레르기가 있어요."], meals)
    assert OpenCheck.model_validate(found).kind == "sensitive" and found["sentence"] is None
    assert found["problem"] == (
        "알레르기 메모가 있는 아이예요. 점심 '달걀말이'에 달걀, 오후 간식 '우유'에 우유가 들어 있어요. "
        "실제로 무엇을 먹었는지 확인해 주세요. 식단표의 번호·음식 이름과 돌봄 메모만 맞춰 봤어요.")
    assert check(["달걀 알레르기"], []) is None and check([], meals) is None
