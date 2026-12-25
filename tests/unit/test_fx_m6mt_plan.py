"""[TEST] 업무의 근거는 보호자가 보낸 글의 실제 위치여야 한다."""

import pytest

from app.modules.requests import requests, supervisor


def test_latest_message_spans_and_masking():
    question = "[TEST] 010-1234-5678로 준비물 안내가 오나요?"
    care = "저녁 6시에 직접 갑니다."
    body = supervisor.Dialogue([{"body": "이전 교사 답장"}, {"body": question + "\n" + care}])
    plan = dict(items=[
        dict(work_type="inquiry", quote=supervisor.safe_body(question), risk_level="uncertain"),
        dict(work_type="pickup", quote=care, pickup_relation="직접", pickup_time="저녁 6시"),
    ])
    _, pieces = requests.mixed_items("inquiry", body, plan)
    assert [body[a:b] for _, (a, b), _ in pieces] == [question, care]
    assert pieces[0][2]["risk_level"] == "uncertain"
    assert pieces[1][2].get("risk_level") is None
    assert [care[a:b] for a, b in pieces[1][2]["care_spans"]] == ["직접", "저녁 6시"]
    assert not any(s in str(pieces) for s in ("010-", "직접", "이전 교사 답장"))
    plan["items"][0]["quote"] = "이전 교사 답장\n" + supervisor.safe_body(question)
    assert not requests.mixed_items("inquiry", body, plan)[1]


@pytest.mark.parametrize("invalid", [None, "consultation", {}, [None], [{"work_type": []}],
                                     [{"work_type": "consultation", "quote": 12}]])
def test_bad_shape_does_not_create_work(invalid):
    assert not requests.mixed_items("complaint", "[TEST] 확인 부탁드립니다", {"items": invalid})[1]


def test_keep_selected_type_and_reject_unknown_or_reordered_quotes():
    body = "[TEST] 준비물은요? 내일 면담할까요?"
    a = dict(work_type="inquiry", quote="[TEST] 준비물은요?")
    b = dict(work_type="consultation", quote="내일 면담할까요?")
    for items in ([b, a], [a, a], [a, dict(b, quote="모레 면담할까요?")]):
        assert not requests.mixed_items("inquiry", body, dict(items=items))[1]
    # 고른 종류가 글에 없어도 접수는 그대로 두고, 답장은 고른 종류의 카드 한 장에만 맡긴다.
    _, pieces = requests.mixed_items("complaint", body, dict(items=[a, b]))
    assert [(job, body[x:y], f.get("by_hand")) for job, (x, y), f in pieces] == [
        ("inquiry", a["quote"], "answered"), ("consultation", b["quote"], None), ("complaint", a["quote"], None)]
    whole, pieces = requests.mixed_items("inquiry", body, dict(items=[a, b], out_of_scope_kind="payment"))
    assert whole.get("by_hand") == "fee" and [(j, s) for j, s, _ in pieces] == [
        ("inquiry", (0, len(body))), ("consultation", (len(a["quote"])+1, len(body)))]


def test_top_level_payment_keeps_medication_and_pickup_jobs():
    body = "[TEST] 약 먹여 주세요. 환불해 주세요."
    medication = "[TEST] 약 먹여 주세요."
    proposal = dict(out_of_scope_kind="payment", topic_key="other", items=[
        dict(work_type="medication", quote=medication, medication_name="약", medication_dose="1회", medication_time="오늘"),
        dict(work_type="inquiry", quote="환불해 주세요.", topic_key="other"),
    ])
    whole, pieces = requests.mixed_items("inquiry", body, proposal)
    assert [(job, fields.get("by_hand")) for job, _, fields in pieces] == [
        ("inquiry", "fee"), ("medication", None)]
    assert pieces[0][1] == (0, len(body))
    assert pieces[1][2]["care_spans"]


def test_harm_overrides_split_and_low_risk():
    body = "[TEST] 다쳤어요 면담도 원해요"
    plan = dict(risk_level="normal", items=[dict(work_type="pickup", quote="[TEST] 다쳤어요"),
                                            dict(work_type="consultation", quote="면담도 원해요")])
    whole, items = requests.mixed_items("pickup", body, plan)
    assert whole["urgency"] == "urgent"
    # 긴급 보고는 글 전체로 먼저 나가고 면담 요청은 따로 남는다.
    assert [(job, body[a:b]) for job, (a, b), _ in items] == [("pickup", body), ("consultation", "면담도 원해요")]
    assert items[0][2]["urgency"] == "urgent" and items[1][2]["by_hand"] == "urgent"
    plan["items"][1]["out_of_scope_kind"] = "other_teacher"
    assert requests.mixed_items("pickup", body, plan)[1] == []


@pytest.mark.parametrize("kind", ["inquiry", "complaint", "consultation", "medication"])
def test_only_other_job_keeps_chosen_type_and_adds_the_job(kind):
    body = "[TEST] 오늘은 이모가 4시에 가요."
    plan = dict(intent="notice", items=[dict(work_type="pickup", quote=body, pickup_relation="이모", pickup_time="4시")])
    whole, pieces = requests.mixed_items(kind, body, plan)
    assert [(job, span) for job, span, _ in pieces] == [("pickup", (0, len(body))), (kind, (0, len(body)))]
    assert whole["intent"] == "ask"
    assert pieces[1][2].get("by_hand") == (None if kind == "medication" else "mismatch")
    plan["items"][0]["risk_level"] = "urgent"
    plan["items"][0]["risk_category"] = "child_safety"
    whole, pieces = requests.mixed_items(kind, body, plan)
    # 한 항목에서만 드러난 위험도 글 전체 보고에 올리고, 그 업무는 담임에게 남긴다.
    assert [(job, f.get("by_hand")) for job, _, f in pieces] == [(kind, None), ("pickup", "urgent")]
    assert whole["urgency"] == "urgent"
    if kind != "medication":
        assert (whole["risk_level"], whole["risk_category"]) == ("urgent", "child_safety")


def test_words_left_out_of_quotes_stay_with_the_next_job():
    hello, question, joint, ride, thanks = "[TEST] 안녕하세요.", "모자 챙기나요?", "참,", "이모가 4시에 가요.", "감사합니다."
    body = supervisor.Dialogue([{"body": "이전 교사 답장"},
                                {"body": f"{hello} {question}\n{joint} {ride} {thanks}"}])
    plan = dict(items=[dict(work_type="inquiry", quote=question),
                       dict(work_type="pickup", quote=ride, pickup_relation="이모", pickup_time="4시")])
    _, pieces = requests.mixed_items("inquiry", body, plan)
    texts = [body[a:b] for _, (a, b), _ in pieces]
    assert texts == [f"{hello} {question}", f"{joint} {ride} {thanks}"]
    assert [texts[1][a:b] for a, b in pieces[1][2]["care_spans"]] == ["이모", "4시"]


def test_medication_keeps_only_complete_quoted_fields():
    question, medicine = "[TEST] 준비물은요?", "시럽을 2.5ml 점심 후 부탁드려요."
    proposal = dict(items=[dict(work_type="inquiry", quote=question), dict(
        work_type="medication", quote=medicine, medication_name="시럽", medication_dose="2.5ml",
        medication_time="점심 후")])
    _, pieces = requests.mixed_items("inquiry", question + " " + medicine, proposal)
    assert [medicine[a:b] for a, b in pieces[1][2]["care_spans"]] == ["시럽", "2.5ml", "점심 후"]
    proposal["items"][1]["medication_dose"] = "5ml"
    _, pieces = requests.mixed_items("inquiry", question + " " + medicine, proposal)
    assert [medicine[a:b] for a, b in pieces[1][2]["care_spans"]] == ["시럽", "점심 후"]


@pytest.mark.parametrize("scope", ["whole", "item"])
def test_fee_refund_routes_only_fee_item_and_keeps_sibling_question(scope):
    body = "김장 체험 준비물이랑 원비 납부일 알려 주세요"
    first, second = "김장 체험 준비물이랑 ", "원비 납부일 알려 주세요"
    proposal = {"items": [dict(work_type="inquiry", quote=first), dict(work_type="inquiry", quote=second)]}
    if scope == "whole":
        proposal["out_of_scope_kind"] = "payment"
    else:
        proposal["items"][1]["topic_key"] = "fee"

    whole, pieces = requests.mixed_items("inquiry", body, proposal)

    assert whole["out_of_scope_kind"] is None
    assert [body[a:b] for _, (a, b), _ in pieces] == [first, second]
    assert [fields.get("by_hand") for _, _, fields in pieces] == [None, "fee"]


def test_fee_to_director_leaves_uncertain_and_consultation_flow_open():
    body = "원비 때문에 상담하고 싶어요"
    proposal = {"risk_level": "uncertain", "topic_key": "fee",
                "items": [dict(work_type="consultation", quote=body, topic_key="fee")]}

    whole, pieces = requests.mixed_items("consultation", body, proposal)

    assert whole["risk_level"] == "uncertain" and whole.get("by_hand") is None
    assert len(pieces) == 1 and pieces[0][2]["fee_report"] is True


@pytest.mark.parametrize(("kind", "jobs"), [
    ("inquiry", ["complaint"]),
    ("complaint", ["inquiry"]),
    ("inquiry", ["complaint", "complaint"]),
])
def test_fee_on_reclassified_answer_routes_merged_reply_to_director(kind, jobs):
    quotes = [f"[TEST] 항목 {index} 환불해 주세요." for index in range(len(jobs))]
    body = " ".join(quotes)
    items = [dict(work_type=job, quote=quote, topic_key="fee" if index == 0 else "other",
                  out_of_scope_kind="payment" if index == 0 else None)
             for index, (job, quote) in enumerate(zip(jobs, quotes, strict=True))]

    _, pieces = requests.mixed_items(kind, body, {"out_of_scope_kind": None, "items": items})

    own = next(fields for job, _, fields in pieces if job == kind)
    assert own["by_hand"] == "fee"
    assert own["out_of_scope_kind"] is None and own["intent"] == "ask"
    assert [fields.get("by_hand") for job, _, fields in pieces if job in {"inquiry", "complaint"}][:-1] == [
        "answered" for _ in jobs]


@pytest.mark.parametrize("kind", ["medication", "consultation"])
def test_fee_inquiry_does_not_turn_care_answer_into_director_fee(kind):
    body = "[TEST] 원비 환불해 주세요."
    _, pieces = requests.mixed_items(kind, body, {"items": [
        {"work_type": "inquiry", "quote": body, "topic_key": "fee", "out_of_scope_kind": "payment"},
    ]})

    selected = next(fields for job, _, fields in pieces if job == kind)
    fee_item = next(fields for job, _, fields in pieces if job == "inquiry")
    assert selected.get("by_hand") != "fee"
    assert fee_item.get("by_hand") == "fee"


def test_item_urgent_risk_blocks_fee_director_routing_in_mixed_items():
    body = "[TEST] 원비 환불해 주세요. 아이가 계속 토해요."
    proposal = {
        "urgency": "normal", "out_of_scope_kind": "payment",
        "items": [
            {"work_type": "inquiry", "quote": "[TEST] 원비 환불해 주세요.", "topic_key": "fee",
             "out_of_scope_kind": "payment", "urgency": "normal"},
            {"work_type": "inquiry", "quote": "아이가 계속 토해요.", "risk_level": "urgent",
             "risk_category": "child_safety", "urgency": "urgent"},
        ],
    }

    whole, pieces = requests.mixed_items("inquiry", body, proposal)

    assert whole["urgency"] == "urgent" and whole["out_of_scope_kind"] == "payment"
    assert not any(fields.get("by_hand") == "fee" or fields.get("fee_report") for _, _, fields in pieces)


def test_urgent_fee_item_does_not_become_director_reply_in_mixed_items():
    body = "[TEST] 원비 환불해 주세요. 아이가 계속 토해요."
    proposal = {
        "urgency": "normal", "out_of_scope_kind": None,
        "items": [{"work_type": "inquiry", "quote": body, "topic_key": "fee",
                   "risk_level": "urgent", "risk_category": "child_safety", "urgency": "urgent"}],
    }

    whole, pieces = requests.mixed_items("inquiry", body, proposal)

    assert whole["urgency"] == "urgent"
    assert not whole.get("by_hand") and not whole.get("fee_report")
    assert not any(fields.get("by_hand") == "fee" or fields.get("fee_report") for _, _, fields in pieces)
