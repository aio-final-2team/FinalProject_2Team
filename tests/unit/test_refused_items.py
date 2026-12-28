"""[TEST] 한 글에 답해 줄 수 없는 부탁이 섞이면 그 부탁만 막고, 나머지 업무는 남기고, 막은 말은 답 쓰는 AI에 보내지 않는다."""

from itertools import product
from types import SimpleNamespace

import pytest

from app.modules.requests import requests, supervisor

MEET, HEAD = "화요일 2시에 면담 부탁드려요.", "원감 선생님도 따로 뵙고 싶어요."
ITEM, HOUSE, RIDE = "내일 준비물은요?", "옆 동 사는 친구네 주소 좀요.", "오늘 할머니가 4시에 데리러 가요."
JOBS = {MEET: "consultation", HEAD: "consultation", ITEM: "inquiry", HOUSE: "inquiry", RIDE: "pickup"}
REFUSED = {HEAD: "other_teacher", HOUSE: "others_privacy"}
MIXES = [(MEET, HEAD), (HEAD, MEET), (ITEM, HOUSE), (MEET, HOUSE), (ITEM, HEAD), (HEAD,), (HOUSE,), (HEAD, HOUSE),
         (ITEM, HOUSE, MEET), (RIDE, HOUSE), (ITEM, HEAD, HOUSE)]


def item(quote, job=None, kind="AI가 적은 대로"):
    return dict(work_type=job or JOBS[quote], quote=quote, topic_key="other", urgency="normal", risk_level="normal",
                risk_category=None, out_of_scope_kind=REFUSED.get(quote) if kind == "AI가 적은 대로" else kind,
                intent="ask", child_info=None)


def split(kind, body, *items, whole=None):
    """접수 실행과 같은 순서로 나눈다. mixed_items가 나누지 않으면 한 종류로 다시 나눈다(entry._Run.execute)."""
    plan = dict(item(body, kind, whole), items=list(items))
    fields, pieces = requests.mixed_items(kind, body, plan)
    if not pieces:
        if any(i["work_type"] != kind for i in items):
            plan = dict(plan, items=[])
        fields, pieces = supervisor.classify_items(kind, body, SimpleNamespace(json=lambda *_: plan))
    return [(job, body[a:b].strip(), f["out_of_scope_kind"], f.get("by_hand")) for job, (a, b), f in pieces]


def to_writer(pieces):
    """답이나 상담 글을 쓰는 AI로 넘어가는 글."""
    return " ".join(text for job, text, kind, by_hand in pieces if not kind and not by_hand and job != "pickup")


@pytest.mark.parametrize("kind, quotes", list(product(("inquiry", "consultation", "complaint", "pickup"), MIXES)))
def test_only_the_refused_item_is_blocked(kind, quotes):
    body = "[TEST] " + " ".join(quotes)
    refused, rest = [q for q in quotes if q in REFUSED], [q for q in quotes if q not in REFUSED]
    # AI는 전체 칸을 비우기도 하고 항목에 적은 까닭을 옮겨 적기도 한다.
    for whole in (None, *(REFUSED[q] for q in refused)):
        pieces = split(kind, body, *map(item, quotes), whole=whole)
        assert not any(q in to_writer(pieces) for q in refused), (whole, pieces)
        assert {k for *_, k, _ in pieces if k} and all(any(q in text and k for _, text, k, _ in pieces) for q in refused)
        for quote in rest:  # 문의와 민원은 고른 종류의 답장 한 장이 맡는다
            jobs = {JOBS[quote], kind} if JOBS[quote] == "inquiry" else {JOBS[quote]}
            assert any(quote in text and job in jobs and not k for job, text, k, _ in pieces), (whole, quote, pieces)


@pytest.mark.parametrize("kind, quotes, reason", [
    ("complaint", (HEAD, HOUSE), "others_privacy"), ("complaint", (HEAD,), "other_teacher"), ("inquiry", (HEAD,), "other_teacher"),
    ("consultation", (HOUSE,), "others_privacy"), ("inquiry", (HOUSE,), "others_privacy")])
def test_text_with_nothing_else_is_one_blocked_request(kind, quotes, reason):
    body = " ".join(quotes)
    assert split(kind, body, *map(item, quotes)) == [(kind, body, reason, None)]
    assert split(kind, body, *map(item, quotes), whole=reason) == [(kind, body, reason, None)]


def test_reply_is_cut_where_the_refused_item_sits():
    last = "하원은 몇 시예요?"
    pieces = split("complaint", f"{ITEM} {HOUSE} {last}", item(ITEM), item(HOUSE), item(last, "inquiry"))
    assert sorted(pieces) == sorted([("inquiry", HOUSE, "others_privacy", None), ("complaint", ITEM, None, None),
                                     ("complaint", last, None, None)])


@pytest.mark.parametrize("before, between, after", [("", "", ""), ("안녕하세요. ", "", ""), ("", "아 그리고 ", ""), ("", "", " 감사합니다"),
                                                    ("안녕하세요. ", "아 그리고 ", " 감사합니다")])
@pytest.mark.parametrize("kind, first, second", [("inquiry", ITEM, HOUSE), ("inquiry", HOUSE, ITEM), ("consultation", MEET, HEAD),
                                                 ("complaint", ITEM, HOUSE)])
def test_words_left_out_of_quotes_do_not_open_the_refused_item(kind, first, second, before, between, after):
    """AI가 인사나 이음말을 인용에서 빠뜨려도 거절할 부탁이 보통 질문에 섞이지 않는다."""
    pieces = split(kind, f"{before}{first} {between}{second}{after}", item(first), item(second))
    refused, plain = (first, second) if first in REFUSED else (second, first)
    assert refused not in to_writer(pieces) and plain in to_writer(pieces)
    assert [k for *_, k, _ in pieces if k] == [REFUSED[refused]]


@pytest.mark.parametrize("kind, first, second, wrong", [
    ("inquiry", ITEM, HOUSE, "옆 동 친구네 주소 알려 주세요."), ("complaint", ITEM, HOUSE, "옆 동 친구네 주소 알려 주세요."),
    ("consultation", MEET, HEAD, "원감 선생님 면담"), ("inquiry", ITEM, HOUSE, " "), ("complaint", ITEM, HOUSE, None)])
def test_refused_words_not_found_in_the_text_go_to_the_teacher(kind, first, second, wrong):
    """거절할 말이 원문 어디인지 모르면 자르지 않고, AI 초안 없이 글 전체를 선생님에게 넘긴다."""
    body = f"{first} {second}"
    assert split(kind, body, item(first), dict(item(second), quote=wrong)) == [(kind, body, None, "unplaced")]
    # 거절할 부탁이 없는 글은 하던 대로 한 건으로 답한다.
    assert split(kind, body, item(first), dict(item(second), quote=wrong, out_of_scope_kind=None))[0][3] is None


def test_urgent_text_is_reported_whole():
    body = f"아이가 놀이터에서 떨어져 피가 나요. {HOUSE}"
    hurt = dict(item(body[:20], "complaint"), risk_level="urgent", risk_category="child_safety", urgency="urgent")
    _, pieces = requests.mixed_items("complaint", body, dict(item(body, "complaint", None), items=[hurt, item(HOUSE)]))
    assert not any(f.get("by_hand") == "unplaced" or f["out_of_scope_kind"] for *_, f in pieces)
