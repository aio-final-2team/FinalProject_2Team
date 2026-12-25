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
    assert not requests.mixed_items("inquiry", body, dict(items=[a, b], out_of_scope_kind="payment"))[1]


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


def test_care_values_stay_in_place_when_an_answered_question_is_cut_off():
    """약속한 질문을 이으며 이미 답한 앞 글을 잘라 내도, 투약 값의 위치는 남은 글에서 같은 말을 가리킨다."""
    asked, medicine = "[TEST] 실내화 챙기나요?", "해열제 5ml 먹여 주세요."
    rows = [("parent", "[TEST] 준비물이랑 출발 시각은요?"), ("teacher", "물통이요."), ("parent", asked),
            ("teacher", "네, 챙겨 주세요."), ("parent", f"{medicine} 도시락도 싸나요?")]
    messages = [dict(id=i, sender_role=role, body=body) for i, (role, body) in enumerate(rows, 1)]
    promise = dict(work_type="inquiry", evidence_start=0, evidence_end=len(rows[0][1]), promised=True, flags={"child_info": None})
    body = supervisor.Dialogue(messages, 3, [promise])
    whole, pieces = requests.mixed_items("inquiry", body, dict(items=[
        dict(work_type="medication", quote=medicine, medication_name="해열제", medication_dose="5ml"),
        dict(work_type="inquiry", quote="도시락도 싸나요?")]))
    pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    care, = [(body[a:b], fields) for job, (a, b), fields in pieces if job == "medication"]
    assert care[0] == medicine and [care[0][a:b] for a, b in care[1]["care_spans"]] == ["해열제", "5ml"]
