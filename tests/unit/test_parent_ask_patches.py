"""[TEST] F16의 현재 카드 전체에 변경 칸만 패치해요. 이전 값은 새 글에 없어도 남아요."""

from datetime import date

from app.core import parent_ask
from app.modules.parent_ask.patches import current

TODAY = date(2026, 12, 30)


def pending(two=False):
    care = dict(medication_name="기침 시럽", medication_dose="3ml", medication_time="점심 먹은 뒤")
    send = dict(type="medication", date="2026-12-31", care=care)
    if two:
        send.update(care={}, meds=[care, dict(medication_name="가루약", medication_dose="1포", medication_time="점심 먹은 뒤")])
    return dict(child_id="child", text="[TEST] 내일 약 부탁해요", source="ai", sends=[send], choices=[], state="pending")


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


def test_f15_direct_date_not_in_prior_text_is_preserved():
    state = pending()
    state["text"] = "[TEST] 기침 시럽 먹여 주세요"
    state["sends"][0]["date"] = None
    state = current(state, [dict(id="0", dates=["2026-12-31"])])
    result = apply("[TEST] 양만 2ml로요", [dict(id="0", care=dict(medication_dose="2ml"))], state)
    assert result["sends"][0]["dates"] == ["2026-12-31"]
    assert result["_choices"][0]["dates"] == ["2026-12-31"]


def test_date_changes_need_this_turn_date_quote():
    bad = apply("[TEST] 양만 2ml로요", [dict(id="0", date="2026-12-30")])
    assert bad["sends"][0]["date"] == "2026-12-31" and bad["sends"][0]["patch_error"]
    good = apply("[TEST] 날짜만 1월 4일로요", [dict(id="0", date="2027-01-04", date_quote="1월 4일")])
    assert good["sends"][0]["dates"] == ["2027-01-04"]


def test_lookup_retains_entire_current_pending_state():
    state = pending(True)
    result = parent_ask.validate_many(dict(send=[], patches=[], look=[dict(what="meal")]), TODAY,
                                      text="[TEST] 오늘 식단 보여 주세요", pending=state)
    assert result["look"] and result["sends"][0]["meds"] == state["sends"][0]["meds"]
    assert result["sends"][0]["date"] == state["sends"][0]["date"]
    assert result["sends"][0]["body"] == result["sends"][0]["source_text"] == state["text"]
    assert result["changed_cards"] == [] and result["send"] is None
