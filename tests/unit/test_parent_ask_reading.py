"""[TEST] 같은 첫 읽기에서 여러 부탁과 미전송 카드의 날짜를 함께 다뤄요."""

import json
from datetime import date

from app.core import parent_ask

DAY = date(2026, 12, 30)


class Model:
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def json(self, system, user):
        self.seen.append(json.loads(user))
        return self.answer


def test_one_read_produces_pickup_and_medication_without_losing_legacy_send():
    text = "[TEST] 내일 엄마가 네 시에, 콧물약도"
    model = Model(dict(send=[dict(type="pickup", quote="내일 엄마가 네 시에", date="2026-12-31",
                                  care=dict(pickup_relation="엄마", pickup_time="네 시")),
                            dict(type="medication", quote="콧물약도", date="2026-12-31", care=dict(medication_name="콧물약"))]))
    result = parent_ask.plan(text, today=DAY, model=model, multiple=True)
    assert len(model.seen) == 1
    assert [s["type"] for s in result["sends"]] == ["pickup", "medication"]
    assert result["send"]["type"] == "pickup" and result["sends"][0]["care"]["pickup_time"] == "16:00"


def test_945_pending_date_and_unchanged_medications_survive_time_and_dose_edits():
    pending = dict(text="[TEST] 내일 콧물약과 가루약", sends=[dict(type="medication", date="2026-12-31",
        meds=[dict(medication_name="콧물약"), dict(medication_name="가루약")], care={})])
    for text, value in [("[TEST] 시간은 점심 먹고요", dict(medication_time="점심 먹고")),
                        ("[TEST] 양은 3ml요", dict(medication_dose="3ml"))]:
        model = Model(dict(patches=[dict(id="0", care=value)]))
        result = parent_ask.plan(text, today=DAY, model=model, multiple=True, pending=pending)
        assert result["sends"][0]["date"] == "2026-12-31"
        assert result["sends"][0]["meds"] == pending["sends"][0]["meds"]


def test_pending_replacement_does_not_mix_old_drug_and_lookup_keeps_card():
    pending = dict(text="[TEST] 내일 콧물약 2.5ml", sends=[dict(type="medication", date="2026-12-31",
                                                            care=dict(medication_name="콧물약", medication_dose="2.5ml"))])
    model = Model(dict(patches=[dict(id="0", action="replace", care=dict(medication_name="연고"))]))
    send = parent_ask.plan("[TEST] 연고로 바꿔요", today=DAY, model=model, multiple=True, pending=pending)["sends"][0]
    assert send["date"] == "2026-12-31" and send["care"] == dict(medication_name="연고")
    lookup = parent_ask.plan("[TEST] 내일 식단은?", today=DAY, model=Model(dict(send=[], look=[dict(what="meal")])),
                             multiple=True, pending=pending)
    assert lookup["sends"][0]["care"]["medication_name"] == "콧물약" and lookup["look"]


def test_sensitive_boundary_and_sent_request_stay_separate_from_pending():
    model = Model(dict(send=[], adds_to_sent=True))
    just_sent = dict(type="medication", text="[TEST] 하늘이 내일 콧물약 010-1234-5678", dates=[date(2026, 12, 31)])
    result = parent_ask.plan("[TEST] 약은 파란통이에요 010-1234-5678", today=DAY, model=model, multiple=True,
                             just_sent=just_sent, names=["하늘"])
    raw = json.dumps(model.seen, ensure_ascii=False)
    assert "010-1234-5678" not in raw and "하늘" not in raw and "pending" not in model.seen[0]
    assert result["adds_to_sent"] and result["send"] is None and not result["sends"]


def test_single_drug_dose_update_keeps_original_day_and_drug():
    pending = dict(text="[TEST] 내일 콧물약 2.5ml 점심 먹고", sends=[dict(type="medication", date="2026-12-31",
        care=dict(medication_name="콧물약", medication_dose="2.5ml", medication_time="점심 먹고"))])
    model = Model(dict(patches=[dict(id="0", care=dict(medication_dose="3ml"))]))
    result = parent_ask.plan("[TEST] 양은 3ml요", today=DAY, model=model, pending=pending, multiple=True)["sends"][0]
    assert result["date"] == "2026-12-31"
    assert result["care"] == dict(medication_name="콧물약", medication_dose="3ml", medication_time="점심 먹고")


def test_two_drugs_update_may_repeat_names_already_on_the_card():
    pending = dict(text="[TEST] 내일 콧물약 2.5ml 가루약 한봉지", sends=[dict(type="medication", date="2026-12-31",
        meds=[dict(medication_name="콧물약", medication_dose="2.5ml"), dict(medication_name="가루약", medication_dose="한봉지")])])
    model = Model(dict(patches=[dict(id="0", meds=[
        dict(id="0", care=dict(medication_name="콧물약", medication_dose="3ml")),
        dict(id="1", care=dict(medication_name="가루약", medication_dose="한봉지"))])]))
    send = parent_ask.plan("[TEST] 콧물약 양은 3ml요", today=DAY, model=model, pending=pending, multiple=True)["sends"][0]
    assert send["date"] == "2026-12-31"
    assert send["meds"] == [dict(medication_name="콧물약", medication_dose="3ml"), dict(medication_name="가루약", medication_dose="한봉지")]


def test_chosen_care_and_malformed_send_fall_back_without_dropping_the_card():
    result = parent_ask.plan("[TEST] 부탁해요", today=DAY, model=Model(dict(send=[])), chosen="medication", multiple=True)
    assert result["send"]["type"] == "medication" and result["send"]["date_unclear"]
    result = parent_ask.plan("[TEST] 부탁해요", today=DAY, model=Model(dict(send="wrong")), multiple=True)
    assert result["source"] == "rule"


def test_each_request_keeps_only_quoted_context_needed_to_read_it_alone():
    text = "[TEST] 1월 4일은 엄마가 가요. 그날 선생님과 잠깐 상담도 하고 싶어요"
    model = Model(dict(send=[dict(type="pickup", date="2027-01-04", quote="1월 4일은 엄마가 가요."),
        dict(type="consultation", quote="그날 선생님과 잠깐 상담도 하고 싶어요", context=["1월 4일은"]) ]))
    result = parent_ask.plan(text, today=DAY, model=model, multiple=True)
    assert result["sends"][1]["body"] == "1월 4일은\n그날 선생님과 잠깐 상담도 하고 싶어요"


def test_context_taken_from_the_message_before_does_not_throw_the_answer_away():
    """[TEST] 앞 글("오늘 엄마가 갈게요")을 근거로 든 맞는 답을 버리면 다시 묻다가 시간이 넘어요."""
    text, said = "[TEST] 아빠가 대신 갑니다.", "오늘 엄마가 갈게요."
    row = dict(type="pickup", quote="아빠가 대신 갑니다.", date="2026-12-30", care=dict(pickup_relation="아빠"))
    model = Model(dict(send=[dict(row, context=[said])]))
    result = parent_ask.plan(text, recent=[said], today=DAY, model=model, multiple=True)
    assert result["source"] == "ai" and len(model.seen) == 1
    assert result["sends"][0]["date"] == "2026-12-30" and result["sends"][0]["body"] == "아빠가 대신 갑니다."
    # 방금 전한 글도 보호자가 쓴 앞 글이에요
    sent = dict(type="medication", text="내일 점심에 감기약 3ml", dates=[date(2026, 12, 31)], teacher_asked=False)
    model = Model(dict(send=[dict(type="medication", quote="유산균도 부탁드려요", same_time=True, date=None,
                                  care=dict(medication_name="유산균"), context=["내일 점심에 감기약 3ml"])]))
    result = parent_ask.plan("[TEST] 유산균도 부탁드려요", today=DAY, model=model, multiple=True, just_sent=sent)
    assert result["sends"][0]["date"] == "2026-12-31" and result["sends"][0]["body"] == "유산균도 부탁드려요"
    # 아무도 쓰지 않은 문장을 근거로 들면 지금처럼 쓰지 않아요
    model = Model(dict(send=[dict(row, context=["내일은 삼촌이 갈게요."])]))
    assert parent_ask.plan(text, recent=[said], today=DAY, model=model, multiple=True)["source"] == "rule"


def test_masked_phone_number_in_a_quote_goes_back_to_what_the_parent_wrote():
    """[TEST] AI에는 전화번호를 가려서 준다. 가린 채 옮겨 적었다고 맞는 답을 버리지 않아요."""
    text = "[TEST] 내일 콧물약 먹여 주세요. 연락은 010-1234-5678이에요. 두 시에요"
    medicine = dict(type="medication", quote="내일 콧물약 먹여 주세요.", date="2026-12-31", care=dict(medication_name="콧물약"),
                    context=["연락은 [전화번호]이에요."])
    model = Model(dict(send=[medicine]))
    result = parent_ask.plan(text, today=DAY, model=model, multiple=True)
    assert "010-1234-5678" not in json.dumps(model.seen, ensure_ascii=False)
    assert result["source"] == "ai" and result["sends"][0]["body"] == "연락은 010-1234-5678이에요.\n내일 콧물약 먹여 주세요."
    model = Model(dict(send=[dict(medicine, context=[]), dict(type="inquiry", quote="연락은 [전화번호]이에요. 두 시에요", date=None)]))
    result = parent_ask.plan(text, today=DAY, model=model, multiple=True)
    assert [row["body"] for row in result["sends"]] == ["내일 콧물약 먹여 주세요.", "연락은 010-1234-5678이에요. 두 시에요"]
    assert parent_ask.as_written("없는 [전화번호]", text) == "없는 [전화번호]"


def test_phone_number_on_an_open_card_never_reaches_the_ai():
    """[TEST] 열린 카드의 글과 칸도 이번 글처럼 가려서 줘요. 카드에는 보호자가 쓴 그대로 남아요."""
    card = dict(type="pickup", date="2026-12-31", body="[TEST] 내일 이모가 가요. 010-1234-5678", care=dict(pickup_name="010-1234-5678"))
    model = Model(dict(patches=[dict(id="0", care=dict(pickup_time="4시"))]))
    result = parent_ask.plan("[TEST] 4시에 가요", today=DAY, model=model, multiple=True, pending=dict(text=card["body"], sends=[card]))
    assert "010-1234-5678" not in json.dumps(model.seen, ensure_ascii=False)
    assert result["sends"][0]["body"].startswith(card["body"]) and result["sends"][0]["care"]["pickup_time"] == "16:00"


def test_quote_with_a_word_added_keeps_what_the_parent_wrote():
    """[TEST] AI가 "내일"을 보태 옮겨도 맞는 답을 버리지 않고, 카드에는 보호자가 쓴 구절만 남아요."""
    text = "[TEST] 내일 감기약 5ml 점심 먹고 먹여 주세요. 하원은 이모가 3시 반에 데리러 가요."
    med = dict(type="medication", quote="내일 감기약 5ml 점심 먹고 먹여 주세요.", date="2026-12-31", care=dict(medication_name="감기약"))
    pickup = dict(type="pickup", quote="내일 하원은 이모가 3시 반에 데리러 가요.", date="2026-12-31", care=dict(pickup_relation="이모"))
    model = Model(dict(send=[med, pickup]))
    result = parent_ask.plan(text, today=DAY, model=model, multiple=True)
    assert result["source"] == "ai" and len(model.seen) == 1
    assert [row["body"] for row in result["sends"]] == ["내일 감기약 5ml 점심 먹고 먹여 주세요.", "하원은 이모가 3시 반에 데리러 가요."]
    # 보호자가 쓰지 않은 말로 지어 낸 구절은 지금처럼 쓰지 않아요
    model = Model(dict(send=[med, dict(pickup, quote="버스 대신 삼촌 차로 갈게요")]))
    assert parent_ask.plan(text, today=DAY, model=model, multiple=True)["source"] == "rule"


def test_only_medication_and_pickup_cards_are_shown_to_the_ai():
    """[TEST] 문의 카드만 열려 있으면 첫 글처럼 읽고, 약 카드와 함께 열려 있으면 문의 카드도 그대로 남아요."""
    ask = dict(type="inquiry", body="[TEST] 요즘 잘 지내나요?")
    med = dict(type="medication", date="2026-12-31", body="[TEST] 내일 콧물약 3ml", care=dict(medication_name="콧물약", medication_dose="3ml"))
    new = dict(type="medication", quote="약은 2ml로 바꿔 주세요", date=None, care=dict(medication_dose="2ml"))
    model = Model(dict(send=[new]))
    result = parent_ask.plan("[TEST] 약은 2ml로 바꿔 주세요", today=DAY, model=model, multiple=True, pending=dict(text=ask["body"], sends=[ask]))
    assert "pending" not in model.seen[0] and [row["type"] for row in result["sends"]] == ["medication"]
    model = Model(dict(patches=[dict(id="0", care=dict(medication_dose="2ml"))]))
    result = parent_ask.plan("[TEST] 약은 2ml로 바꿔 주세요", today=DAY, model=model, multiple=True, pending=dict(text="", sends=[ask, med]))
    assert len(model.seen[0]["pending"]["sends"]) == 1 and result["changed_cards"] == [1]
    assert result["sends"][0] == ask and result["sends"][1]["care"]["medication_dose"] == "2ml"
