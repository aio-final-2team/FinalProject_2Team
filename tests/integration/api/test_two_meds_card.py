"""[TEST] 한 글에 약이 둘 이상이면 보내기 전 카드에 모두 보이고 약마다 하나씩 전해요(폭 390·1280). AI는 가짜 계획만 내요."""

import pytest

from app.core.parent_ask import kst_today
from tests.integration.api.test_buddy_after_send import ask, card, send
from tests.integration.api.test_buddy_ask import planner as planner
from tests.integration.api.test_buddy_ask import say
from tests.integration.api.test_care_day_card import day, form as form, press
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

TEXT = "[TEST] 2시에 감기시럽 3ml, 점심 먹고 가루약 1포 먹여 주세요"
SYRUP = dict(medication_name="감기시럽", medication_dose="3ml", medication_time="2시")
POWDER = dict(medication_name="가루약", medication_dose="1포", medication_time="점심 먹고")


@pytest.mark.parametrize("way", ["first", "chosen", "edited"])
def test_a_missing_medicine_name_must_be_filled_before_sending(form, way):
    """[TEST] m10처럼 줄은 둘인데 이름이 비면 채우기 전에는 보내지 않아요."""
    page, planner, open_form, sent, _ = form
    text = "[TEST] 점심 먹고 감기약 4ml 먹여 주시고 낮잠 전에 팔에 연고 발라 주세요"
    syrup = dict(medication_name="감기약", medication_dose="4ml", medication_time="점심 먹고")
    ointment = dict(medication_time="낮잠 전에")
    if way == "chosen":
        planner.plans["[TEST]"] = ask("medication", date=day(0), meds=[syrup, ointment])
        box = open_form("medication", text)
        press(box)
        box.get_by_text("약 2개를 따로 전해요").wait_for()
    else:
        box = tell(page, planner, text, meds=[syrup, dict(ointment, medication_name="연고") if way == "edited" else ointment])
    if way == "edited":
        box.get_by_role("button", name="연고 고치기").click()
        box.get_by_label("2번째 약 약", exact=True).fill("   ")
    else:
        row = box.get_by_role("listitem", name="2번째 약", exact=True)
        row.get_by_text("낮잠 전에", exact=True).wait_for()
        row.get_by_text("약, 양 칸이 비어 있어요", exact=True).wait_for()
    press(box)
    assert not sent, "[TEST] 이름이 빈 약을 보냈어요"
    box.get_by_role("alert").get_by_text("2번째 약 이름을 적어 주세요.", exact=True).wait_for()
    assert not sent
    if way != "edited":
        box.get_by_role("button", name="2번째 약 고치기").click()
    box.get_by_label("2번째 약 약", exact=True).fill("연고")
    send(page)
    assert len(sent) == 1 and sent[-1]["medications"] == [syrup, dict(ointment, medication_name="연고")]


def tell(page, planner, text=TEXT, **more):
    planner.plans["[TEST]"] = ask("medication", care=None, **{"date": day(0), "meds": [SYRUP, POWDER], **more})
    # 화면을 다시 열어도 그날 대화가 남으니, 부탁마다 새 대화로 시작한다
    page.add_init_script("Object.keys(sessionStorage).filter((k) => k.startsWith('yuchion.v2.buddy.')).forEach((k) => sessionStorage.removeItem(k))")
    page.goto("http://localhost/parent/buddy")
    say(page, text)
    card(page).wait_for()
    return card(page)


def test_both_medicines_are_shown_and_sent_one_by_one(form):
    page, planner, _, sent, _ = form
    box = tell(page, planner)
    box.get_by_text("약 2개를 따로 전해요").wait_for()
    box.get_by_text("감기시럽 · 3ml · 2시").wait_for()
    box.get_by_text("가루약 · 1포 · 점심 먹고").wait_for()
    assert box.get_by_label("약", exact=True).count() == 0  # 약 하나의 칸은 없어요
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    send(page)
    assert sent[-1]["medications"] == [SYRUP, POWDER] and "medication_name" not in sent[-1] and sent[-1]["care_date"] == day(0)
    page.get_by_text("같은 날 먹일 다른 약도 따로 전했어요.").wait_for()
    page.get_by_role("link", name="가루약 · 1포 · 점심 먹고").wait_for()


def test_each_medicine_can_be_fixed_or_taken_out(form):
    page, planner, _, sent, _ = form
    box = tell(page, planner, meds=[SYRUP, dict(medication_name="가루약")])
    box.get_by_text("양, 시간 칸이 비어 있어요").wait_for()
    box.get_by_role("button", name="가루약 고치기").click()
    box.get_by_label("2번째 약 양").fill("1포")
    assert "시간 칸이 비어 있어요" in box.inner_text()
    send(page)
    assert sent[-1]["medications"] == [SYRUP, dict(medication_name="가루약", medication_dose="1포")]
    box = tell(page, planner)
    box.get_by_role("button", name="감기시럽 빼기").click()
    assert [box.get_by_label(name, exact=True).input_value() for name in ("약", "양", "시간")] == ["가루약", "1포", "점심 먹고"]
    send(page)
    assert "medications" not in sent[-1] and (sent[-1]["medication_name"], sent[-1]["medication_dose"]) == ("가루약", "1포")


def test_days_times_medicines_are_counted(form):
    page, planner, _, sent, _ = form
    planner.plans["[TEST]"] = ask("medication", care=None, meds=[SYRUP, POWDER], days={"from": kst_today().isoformat(), "count": 9})
    page.goto("http://localhost/parent/buddy")
    say(page, TEXT)
    box = card(page)
    box.get_by_text("약 2개를 따로 전해요").wait_for()
    days = box.get_by_role("group", name="전할 날짜").get_by_role("button").count()
    box.get_by_text(f"{days}일 동안 날마다 2개씩, 모두 {days * 2}번 전해요.").wait_for()
    send(page)
    assert len(sent[-1]["care_dates"]) == days and len(sent[-1]["medications"]) == 2


def test_a_chosen_form_splits_before_it_is_sent(form):
    """홈의 [투약 부탁하기]처럼 종류를 먼저 고른 카드. 보내기를 누를 때 읽고, 나눈 것을 보여 준 뒤 한 번 더 눌러야 가요."""
    page, planner, open_form, sent, asked = form
    planner.plans["감기시럽"] = ask("medication", care=None, meds=[dict(SYRUP, medication_time=None), POWDER])
    box = open_form("medication", TEXT)
    box.get_by_role("group", name="시간 고르기").get_by_role("button", name="간식 먹은 뒤").click()
    box.get_by_role("button", name="내일(").click()  # 날을 직접 골라도 약이 몇 개인지는 읽어요
    press(box)
    box.get_by_text("글에 약이 2개 있어서 따로 전할게요.").wait_for()
    assert not sent
    send(page)
    assert sent[-1]["medications"] == [dict(SYRUP, medication_time="간식 먹은 뒤"), POWDER]
    assert sent[-1]["care_date"] == day(1) and len(asked) == 1


def test_editing_the_text_reads_the_medicines_again(form):
    page, planner, _, sent, _ = form
    box = tell(page, planner)
    planner.plans = {"시럽만": ask("medication", date=day(0), care=SYRUP), **planner.plans}
    box.get_by_label("선생님께 보낼 말").fill("[TEST] 2시에 감기시럽 3ml 시럽만 먹여 주세요")
    press(box)
    box.get_by_text("고친 글에서 약을 다시 읽었어요.").wait_for()
    assert box.get_by_label("약", exact=True).input_value() == "감기시럽" and not sent
    send(page)
    assert "medications" not in sent[-1] and sent[-1]["medication_dose"] == "3ml"


def test_more_days_for_two_medicines_keep_both(form):
    """둘을 전한 뒤 "내일도 똑같이요"라고 하면 둘 다 늘려요."""
    page, planner, _, sent, _ = form
    tell(page, planner)
    send(page)
    page.get_by_text("같은 날 먹일 다른 약도 따로 전했어요.").wait_for()
    planner.plans = {"똑같이": ask("medication", date=day(1), extends_sent=True, care=None), **planner.plans}
    say(page, "[TEST] 내일도 똑같이요")
    card(page).get_by_text("약 2개를 따로 전해요").wait_for()
    send(page)
    assert sent[-1]["medications"] == [SYRUP, POWDER] and sent[-1]["care_date"] == day(1)
