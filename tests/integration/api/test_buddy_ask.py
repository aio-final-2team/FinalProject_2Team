"""[TEST] 빌드한 웹 '묻고 전하기'를 누른다. AI는 가짜로 계획만 내고, 화면은 기존 API에서 찾은 것을 보여 준다(폭 390·1280)."""

import json

import pytest

from agents import ask as entry
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour


class Planner:
    plans, sent = {}, []

    def __init__(self, role, **_):
        pass

    def json(self, system, user):
        text = json.loads(user)["text"]
        Planner.sent.append(user)
        plan = next((p for key, p in Planner.plans.items() if key in text), None)
        if plan is None:
            raise TimeoutError("[TEST] 8초 넘음")
        return plan


@pytest.fixture
def planner(monkeypatch):
    Planner.plans, Planner.sent = {}, []
    monkeypatch.setattr(entry, "OpenAIModel", Planner)
    return Planner


def say(page, text):
    box = page.get_by_label("유치온 친구에게 말하기")
    box.click()
    box.fill(text)
    page.get_by_role("button", name="보내기", exact=True).click()
    # 한 번 눌러 보내지고, 입력창은 포커스를 잃지 않는다(글자판이 내려가며 첫 누름이 빗나가던 것)
    page.locator(".bubble.me", has_text=text).wait_for()
    assert box.input_value() == ""
    assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == "유치온 친구에게 말하기"


def test_photos_this_week_are_shown_from_the_album_not_sent_to_teacher(tour, planner):
    page, seen = tour
    planner.plans["찍은사진"] = {"look": [{"what": "photos", "from": "2000-01-01", "to": "2999-12-31"}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 이번주 하늘이 찍은사진 있으면 모아서 보내줘")
    page.get_by_text("하늘이 사진").first.wait_for()
    shown = page.locator("main").inner_text()
    assert "알림장에서는 찾을 수 없는" not in shown
    assert "하늘" not in planner.sent[0]  # 이 아이 이름도 가려서 보낸다
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_supplies_this_week_answers_from_notes(tour, planner):
    page, seen = tour
    planner.plans["준비물좀"] = {"look": [{"what": "supplies", "from": "2026-12-21", "to": "2026-12-24"}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 이번주에 챙겨갔던 준비물좀 알려주라")
    page.get_by_text("알림장").filter(has_text="준비물").first.wait_for()
    assert "선생님께 여쭤볼까요" not in page.locator(".bubble.them").first.inner_text()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_medication_with_dose_opens_card_with_date(tour, planner):
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["5ml"] = {"look": [], "send": {"type": "medication", "date": kst_today().isoformat()}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 간식 먹은 뒤 감기약 5ml 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    text = card.inner_text()
    assert "투약으로 보내요" in text and "오늘(" in text, text
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_model_down_falls_back_to_words_and_still_answers(tour, planner):
    page, seen = tour
    posts = []
    page.on("request", lambda r: posts.append(r.url.split("localhost")[-1]) if r.method == "POST" else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 하원 때 할머니가 데리러 가요")
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    assert f"{BASE}/parent/ask" in posts
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])
