"""[TEST] F16의 현재 카드 전체에 변경 칸만 패치해요. 이전 값은 새 글에 없어도 남아요."""

from datetime import date

from app.core import parent_ask

TODAY = date(2026, 12, 30)


def pending(two=False):
    care = dict(medication_name="기침 시럽", medication_dose="3ml", medication_time="점심 먹은 뒤")
    send = dict(type="medication", date="2026-12-31", care=care, body="[TEST] 내일 약 부탁해요")
    if two:
        send.update(care={}, meds=[care, dict(medication_name="가루약", medication_dose="1포", medication_time="점심 먹은 뒤")])
    return dict(text="[TEST] 내일 약 부탁해요", sends=[send])


def apply(text, patches, state=None):
    return parent_ask.validate_many(dict(send=[], patches=patches), TODAY, text=text, pending=state or pending())


def test_new_dose_keeps_date_name_and_time_not_quoted_this_turn():
    result = apply("[TEST] 양만 2ml로 바꿔 주세요", [dict(id="0", care=dict(medication_dose="2ml"))])
    send = result["sends"][0]
    assert send["date"] == "2026-12-31" and send["care"] == dict(medication_name="기침 시럽", medication_dose="2ml", medication_time="점심 먹은 뒤")


def test_add_third_drug_does_not_requote_or_drop_first_two():
    result = apply("[TEST] 여기에 콧물약 2ml도 점심 먹은 뒤 추가해 주세요", [dict(id="0", meds=[
        dict(id=None, care=dict(medication_name="콧물약", medication_dose="2ml", medication_time="점심 먹은 뒤"))])], pending(True))
    send = result["sends"][0]
    assert send["date"] == "2026-12-31"
    assert [med["medication_name"] for med in send["meds"]] == ["기침 시럽", "가루약", "콧물약"]
    assert [med["medication_dose"] for med in send["meds"]] == ["3ml", "1포", "2ml"]


def test_two_drug_time_patch_changes_only_time():
    result = apply("[TEST] 두 약 다 간식 먹은 뒤로요", [dict(id="0", meds=[
        dict(id=str(i), care=dict(medication_time="간식 먹은 뒤")) for i in range(2)])], pending(True))
    meds = result["sends"][0]["meds"]
    assert [med["medication_dose"] for med in meds] == ["3ml", "1포"]
    assert [med["medication_time"] for med in meds] == ["간식 먹은 뒤"] * 2


def test_replacement_clears_only_replaced_drug_fields():
    result = apply("[TEST] 콧물약으로 바꿀게요", [dict(id="0", action="replace", care=dict(medication_name="콧물약"))])
    assert result["sends"][0]["care"] == dict(medication_name="콧물약")
    assert result["sends"][0]["date"] == "2026-12-31"


def test_date_changes_need_this_turn_date_quote():
    bad = apply("[TEST] 양만 2ml로요", [dict(id="0", date="2026-12-30")])
    assert bad["sends"][0]["date"] == "2026-12-31" and bad["changed_cards"] == []
    good = apply("[TEST] 날짜만 1월 4일로요", [dict(id="0", date="2027-01-04", date_quote="1월 4일")])
    assert good["sends"][0]["date"] == "2027-01-04"


def test_lookup_retains_entire_current_pending_state():
    state = pending(True)
    result = parent_ask.validate_many(dict(send=[], patches=[], look=[dict(what="meal")]), TODAY,
                                      text="[TEST] 오늘 식단 보여 주세요", pending=state)
    assert result["look"] and result["sends"][0]["meds"] == state["sends"][0]["meds"]
    assert result["sends"][0]["date"] == state["sends"][0]["date"]
    assert result["sends"][0]["body"] == state["sends"][0]["body"]
    assert result["changed_cards"] == [] and result["send"] is None


def test_one_message_about_two_requests_adds_only_each_part():
    """약을 고치며 하원도 부탁하면 약 카드에는 약 이야기만 붙어요. 보낸 뒤 하원이 두 번 접수되지 않게요."""
    text = "[TEST] 약은 2ml로 바꾸고 내일 하원은 이모가 갈게요"
    result = parent_ask.validate_many(dict(patches=[dict(id="0", care=dict(medication_dose="2ml"))], send=[dict(
        type="pickup", quote="내일 하원은 이모가 갈게요", date="2026-12-31", care=dict(pickup_relation="이모"))]), TODAY, text=text, pending=pending())
    med, pickup = result["sends"]
    assert med["body"] == "[TEST] 내일 약 부탁해요\n2ml" and med["care"]["medication_dose"] == "2ml"
    assert pickup["body"] == "내일 하원은 이모가 갈게요" and result["changed_cards"] == [0, 1]


def test_value_not_in_this_message_leaves_the_card_alone():
    result = apply("[TEST] 양만 바꿔 주세요", [dict(id="0", care=dict(medication_dose="2ml"))])
    assert result["sends"] == pending()["sends"] and result["changed_cards"] == []
