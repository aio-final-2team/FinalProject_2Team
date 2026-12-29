"""[TEST] 업무의 근거는 보호자가 보낸 글의 실제 위치여야 한다."""

from datetime import date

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
        ("consultation", b["quote"], None), ("complaint", a["quote"], None)]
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
    expected = ["pickup", "medication"] if kind == "medication" else ["pickup"]
    assert [job for job, _, _ in pieces] == expected and whole["intent"] == "ask"
    assert all(span == (0, len(body)) and not f.get("by_hand") for _, span, f in pieces)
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


def _payment_follow_up_dialogue(*, carried_fee):
    old, reply, fresh = "[TEST] 원비 환불해 주세요.", "[TEST] 확인해 볼게요.", "[TEST] 준비물은 뭐예요?"
    messages = [dict(id=1, sender_role="parent", body=old),
                dict(id=2, sender_role="teacher", body=reply),
                dict(id=3, sender_role="parent", body=fresh)]
    carried = [dict(work_type="inquiry", evidence_start=0, evidence_end=len(old), promised=False,
                    flags={"by_hand": "fee"})] if carried_fee else []
    return supervisor.Dialogue(messages, carried=carried, divided=1 if carried_fee else 0), fresh


class _PaymentWholeNormalItem:
    def __init__(self, quote, job="inquiry"):
        self.quote, self.job = quote, job

    def json(self, system, user):
        return {"topic_key": "fee", "out_of_scope_kind": "payment", "urgency": "normal", "intent": "ask",
                "items": [{"work_type": self.job, "quote": self.quote, "topic_key": "other",
                           "out_of_scope_kind": None, "urgency": "normal", "intent": "ask"}]}


def test_processed_old_fee_does_not_route_new_single_question_to_director_in_both_split_paths():
    body, fresh = _payment_follow_up_dialogue(carried_fee=True)
    whole, pieces = supervisor.classify_items("inquiry", body, _PaymentWholeNormalItem(fresh))
    new = next((span, fields) for job, span, fields in pieces if job == "inquiry" and span[0] >= body.latest_start)
    assert whole.get("by_hand") is None
    assert new[1].get("by_hand") != "fee" and new[0][0] >= body.latest_start

    whole, pieces = requests.mixed_items("inquiry", body, _PaymentWholeNormalItem(fresh, "consultation").json("", ""))
    new = next((span, fields) for job, span, fields in pieces if job == "consultation")
    assert whole.get("by_hand") is None
    assert new[1].get("by_hand") != "fee" and new[0][0] >= body.latest_start


def test_unprocessed_old_fee_keeps_new_single_question_on_safe_director_route():
    body, fresh = _payment_follow_up_dialogue(carried_fee=False)
    whole, pieces = supervisor.classify_items("inquiry", body, _PaymentWholeNormalItem(fresh))
    item, = pieces
    assert whole.get("by_hand") == "fee" and item[2].get("by_hand") == "fee"
    assert item[1][0] == 0  # 아직 처리하지 않은 앞 글의 환불을 원장 카드 범위에 남긴다

    old = "[TEST] 원비 환불해 주세요."
    proposal = {"topic_key": "fee", "out_of_scope_kind": "payment", "items": [
        {"work_type": "inquiry", "quote": old, "topic_key": "fee", "out_of_scope_kind": "payment"},
        {"work_type": "consultation", "quote": fresh, "topic_key": "other", "out_of_scope_kind": None},
    ]}
    whole, pieces = requests.mixed_items("inquiry", body, proposal)
    director, = [piece for piece in pieces if piece[0] == "inquiry"]
    assert whole.get("by_hand") == "fee" and director[2].get("by_hand") == "fee"
    assert director[1][0] == 0  # 앞 환불 글이 아직 처리되지 않았으므로 원장 카드 범위에 포함한다


def test_unfinished_consultation_keeps_fee_report_when_carried():
    old, fresh = "[TEST] 원비 때문에 상담하고 싶어요.", "[TEST] 가능한 시간이 언제예요?"
    messages = [dict(id=1, sender_role="parent", body=old), dict(id=2, sender_role="parent", body=fresh)]
    carried = [dict(work_type="consultation", evidence_start=0, evidence_end=len(old), promised=False,
                    unfinished=True, flags={"fee_report": True})]
    body = supervisor.Dialogue(messages, carried=carried, divided=1)

    pieces = supervisor.with_carried("consultation", body, {"risk_level": "normal"}, [])
    carried_fields = next(fields for job, (start, _), fields in pieces if job == "consultation" and start == 0)
    assert carried_fields["fee_report"] is True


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


def test_unseen_carried_urgent_clears_fee_route_in_both_split_paths():
    from types import SimpleNamespace

    old, fresh = "[TEST] 아이가 계속 토해요.", "[TEST] 환불해 주세요."
    messages = [dict(id=1, sender_role="parent", body=old), dict(id=2, sender_role="parent", body=fresh)]
    carried = [
        dict(work_type="inquiry", evidence_start=0, evidence_end=len(old), promised=False, unfinished=True,
             flags={"urgency": "urgent", "risk_level": "urgent"}),
        dict(work_type="consultation", evidence_start=0, evidence_end=len(old), promised=False, unfinished=True,
             flags={"fee_report": True}),
    ]
    body = supervisor.Dialogue(messages, carried=carried, divided=1)
    proposal = {"topic_key": "fee", "out_of_scope_kind": "payment", "urgency": "normal", "items": [
        {"work_type": "inquiry", "quote": fresh, "topic_key": "other", "urgency": "normal",
         "out_of_scope_kind": None},
    ]}

    whole, pieces = requests.mixed_items("inquiry", body, proposal)
    pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    cases = [
        (whole, pieces),
        supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: proposal)),
    ]
    for whole, pieces in cases:
        assert whole["urgency"] == "urgent"
        assert not whole.get("by_hand") == "fee" and not whole.get("fee_report")
        assert not any(fields.get("by_hand") == "fee" or fields.get("fee_report")
                       for _, _, fields in pieces)
        assert pieces[0][1] == (0, len(body))
        consultation = next(fields for job, _, fields in pieces if job == "consultation")
        assert consultation["by_hand"] == "urgent" and "fee_report" not in consultation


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


PILL, FEVER, LUNCH, PLEASE = "[TEST] 오늘 해열제 먹었나요?", "어제 39도였어요.", "도시락도 싸나요?", "확인 부탁드려요."


def _split(kind, texts, *items):
    from types import SimpleNamespace

    body = supervisor.Dialogue([dict(id=i, body=text) for i, text in enumerate(texts, 1)], None, (), 0)
    items = [dict(work_type=job, quote=quote, child_info=private) for job, quote, private in items]
    plan = dict(child_info=None, intent="ask", items=items)
    if len({item["work_type"] for item in items}) > 1:
        whole, pieces = requests.mixed_items(kind, body, plan)
        if pieces:
            return body, whole, pieces
        plan["items"] = []
    return body, *supervisor.classify_items(kind, body, SimpleNamespace(json=lambda *_: plan))


@pytest.mark.parametrize("texts,items", [
    ((f"{LUNCH} {PILL}", LUNCH), [("inquiry", LUNCH, None)]),
    ((f"{PILL} {PLEASE}", f"{LUNCH} {PLEASE}"), [("inquiry", LUNCH, None), ("inquiry", PLEASE, None)]),
    ((f"{PILL} {PLEASE}", f"{PLEASE} 4시에 이모가 가요."), [("inquiry", PLEASE, None), ("pickup", "4시에 이모가 가요.", None)]),
], ids=["same-question", "same-ending", "with-pickup"])
def test_same_words_in_two_messages_do_not_count_for_both(texts, items):
    """같은 말이 두 글에 있을 때 인용 하나로 두 글을 읽은 것으로 세지 않아요. 건너뛴 글이 있을 수 있으니 전체를 민감하게 봐요."""
    body, _, pieces = _split("inquiry", texts, *items)
    assert [(span, fields.get("child_info")) for _, span, fields in pieces] == [((0, len(body)), "other")]


def test_same_question_quoted_from_each_message_is_split():
    _, whole, pieces = _split("inquiry", (LUNCH, LUNCH), ("inquiry", LUNCH, None), ("inquiry", LUNCH, None))
    assert len(pieces) == 2 and "child_info" not in whole


@pytest.mark.parametrize("last", ["inquiry", "consultation"])
def test_left_out_words_stay_in_their_own_message(last):
    """민감한 질문 뒤에 빠진 말은 그 질문에 남아요. 뒤에 온 글의 보통 질문에 붙어 AI로 가지 않아요."""
    for texts in ((f"{PILL} {FEVER}", LUNCH), (f"{PILL} {FEVER} {LUNCH}",)):
        body, _, pieces = _split("inquiry", texts, ("inquiry", PILL, "medication"), (last, LUNCH, None))
        assert [body[a:b].strip() for _, (a, b), _ in pieces] == [f"{PILL} {FEVER}", LUNCH]
        assert [fields.get("child_info") for *_, fields in pieces] == ["medication", None]


def test_followup_body_joins_only_what_the_parent_wrote():
    from app.modules.requests.commands import followup_body

    talk = [("parent", "실내화는요? 상담도 하고 싶어요."), ("teacher", "네, 볼게요."), ("parent", "화요일 2시요.")]
    size = len("\n".join(text for _, text in talk))
    dialogue = [dict(sender_role=role, body=text) for role, text in talk]
    assert followup_body(dialogue, dict(evidence_start=7, evidence_end=size)) == "상담도 하고 싶어요.\n화요일 2시요."


def test_meeting_time_is_read_next_to_a_carried_question():
    """이어 받은 질문이 앞에 있어도, 새 글의 상담 항목은 AI가 뽑은 희망 시간을 그대로 읽어요."""
    from types import SimpleNamespace

    from app.modules.orchestration.entry import _Run

    asked, wish = "[TEST] 실내화는요?", "12월 9일 이야기인데 화요일에 상담하고 싶어요."
    carried = dict(work_type="inquiry", evidence_start=0, evidence_end=len(asked), promised=False, flags={"child_info": None})
    body = supervisor.Dialogue([dict(id=1, body=asked), dict(id=2, body=wish)], None, [carried], 1)
    plan = dict(items=[dict(work_type="consultation", quote=wish, intent="ask", slot_quote="화요일")])
    whole, pieces = requests.mixed_items("inquiry", body, plan)
    pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    run = SimpleNamespace(body=body, event=SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=date(2026, 12, 25))))
    _, preferences, wanted = _Run.group_consultations(run, pieces, plan)
    assert list(wanted.values()) == ["화요일"] and all("date_from" not in found for found in preferences.values())


def _talk(*rows, latest, carried=()):
    """divided가 latest보다 앞인 대화. latest번 글부터 아직 나누지 않았어요."""
    messages = [dict(id=i, sender_role=role, body=text) for i, (role, text) in enumerate(rows, 1)]
    return supervisor.Dialogue(messages, None, carried, latest - 1)


@pytest.mark.parametrize("answer", ["방학은 1월 2일입니다. 도시락 챙겨 주세요.", "도시락 챙겨 주세요."])
@pytest.mark.parametrize("latest", [2, 4], ids=["two-unsplit", "old-quoted-too"])
def test_quote_is_never_matched_inside_the_teachers_answer(answer, latest):
    """선생님 답에 보호자와 같은 말이 있어도, 보호자 글에서만 인용을 찾아요. 선생님 글이 질문에 섞이지 않아요."""
    from types import SimpleNamespace

    bag = "도시락 챙겨 주세요."
    body = _talk(("parent", "[TEST] 방학은요?"), ("parent", f"{PILL} {FEVER}"), ("teacher", answer), ("parent", bag), latest=latest)
    items = [dict(work_type="inquiry", intent="ask", quote=q, child_info=c) for q, c in ((PILL, "medication"), (bag, None))]
    _, pieces = supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: dict(items=items)))
    got = [(body[a:b].strip(), fields.get("child_info")) for _, (a, b), fields in pieces]
    assert got[-1] == (bag, None) and pieces[-1][1][1] == len(body)
    assert not any("방학은 1월" in said for said, _ in got)
    assert any(FEVER in said and info for said, info in got) == (latest == 2)  # 이미 나눈 앞 글은 다시 인용해도 새 일이 되지 않아요


def test_only_question_stays_only_when_the_next_message_starts_with_a_joint():
    """뒤 글의 이음말이 인용에서 빠져도, 앞 글이 하나만 물은 질문이라는 표시는 남아요."""
    _, _, pieces = _split("inquiry", (PILL, f"그리고 {LUNCH}"), ("inquiry", PILL, "medication"), ("inquiry", LUNCH, None))
    assert [fields.get("one_question") for *_, fields in pieces] == [True, None]


def test_words_after_a_pickup_do_not_move_to_the_next_question():
    ride, late = "4시에 이모가 가요.", "제가 병원에 있어서요."
    body, _, pieces = _split("inquiry", (f"{ride} {late} {LUNCH}",), ("pickup", ride, None), ("inquiry", LUNCH, None))
    assert [body[a:b] for _, (a, b), _ in pieces] == [f"{ride} {late}", LUNCH]


def _unseen(text, start=0, job="inquiry", **flags):
    return dict(work_type=job, evidence_start=start, evidence_end=start + len(text), promised=False, unfinished=True,
                flags=dict(dict(child_info=None, risk_level="normal", urgency="normal", intent="ask"), **flags))


def test_urgent_question_nobody_saw_makes_the_whole_request_urgent():
    """보고 전에 밀린 긴급 질문이 있으면, 새 글이 보통이어도 글 전체 한 건으로 보고하고 새 질문에 AI 초안을 쓰지 않아요."""
    bad, meet = "[TEST] 선생님이 소리를 질렀대요.", "다음 주에 상담도 하고 싶어요."
    body = _talk(("parent", bad), ("parent", f"{LUNCH} {meet}"), latest=2,
                 carried=[_unseen(bad, risk_level="urgent", urgency="urgent")])
    whole, pieces = requests.mixed_items("inquiry", body, dict(risk_level="normal", items=[
        dict(work_type="inquiry", quote=LUNCH, child_info=None), dict(work_type="consultation", quote=meet)]))
    pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    assert (whole["risk_level"], whole["urgency"], "risk_category" in whole) == ("urgent", "urgent", False)
    assert [(job, span, f.get("by_hand")) for job, span, f in pieces] == [
        ("inquiry", (0, len(body)), None), ("consultation", (body.index(meet), len(body)), "urgent")]


def test_carried_meeting_is_read_from_its_own_message():
    """문의 글에서 못 끝낸 상담 부탁은 새 글의 희망과 따로 남고, 제 글의 희망을 그대로 읽어요. 사이의 귀가 글은 섞이지 않아요."""
    from types import SimpleNamespace

    from app.modules.orchestration.entry import _Run

    ask, ride, new = "다음 주 오후에 상담하고 싶어요.", "4시에 이모가 데리러 가요.", "화요일 가능해요."
    body = _talk(("parent", f"{ask} {ride}"), ("parent", new), latest=2, carried=[_unseen(ask, job="consultation")])
    whole = dict(risk_level="normal", urgency="normal", intent="ask", out_of_scope_kind=None)
    pieces = supervisor.with_carried("inquiry", body, whole, [("consultation", (body.index(new), len(body)), dict(whole))])
    run = SimpleNamespace(body=body, event=SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=date(2026, 12, 28))))
    pieces, preferences, _ = _Run.group_consultations(run, pieces, dict(items=[]))
    assert [body[a:b] for _, (a, b), _ in pieces] == [ask, new]
    assert list(preferences.values()) == [dict(date_from="2027-01-04", date_to="2027-01-10", part_of_day="pm"), dict(weekdays=[1])]


OLD = dict(inquiry="[TEST] 하원 때 가방 챙겨 주나요?", complaint="[TEST] 하원이 자꾸 늦어요.", consultation="다음 주 오후에 상담하고 싶어요.",
           medication="해열제 5ml 먹여 주세요.", pickup="4시에 이모가 데리러 가요.")
RISK = dict(normal={}, private=dict(child_info="medication"), uncertain=dict(risk_level="uncertain"),
            outside=dict(out_of_scope_kind="others_privacy"), urgent=dict(risk_level="urgent", urgency="urgent"))
NEW = dict(question=("inquiry", LUNCH, {}), thanks=("inquiry", "감사합니다.", dict(intent="notice")),
           meeting=("consultation", "월요일 오전으로 상담하고 싶어요.", {}), urgent=("inquiry", "[TEST] 아이가 머리를 다쳐서 피가 나요!", RISK["urgent"]),
           outside=("inquiry", "[TEST] 친구 엄마 번호 알려 주세요.", RISK["outside"]))


def _follow(kind, job, carried, new):
    """앞 글 하나가 이렇게 남은 접수에 새 글이 왔을 때, 새 판의 접수 분류와 항목들이에요."""
    from types import SimpleNamespace

    from app.modules.orchestration.entry import _Run

    work, quote, marks = new
    body = _talk(("parent", OLD[job]), ("parent", quote), latest=2, carried=carried)
    base = dict(risk_level="normal", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None) | marks
    plan = dict(base, items=[dict(base, work_type=work, quote=quote)])
    whole, pieces = requests.mixed_items(kind, body, plan)
    if pieces:
        pieces = supervisor.with_carried(kind, body, whole, pieces)
    else:
        whole, pieces = supervisor.classify_items(kind, body, SimpleNamespace(json=lambda *_: plan))
    run = SimpleNamespace(body=body, event=SimpleNamespace(request_type=kind, scope=SimpleNamespace(today=date(2026, 12, 25))))
    return body, whole, _Run.group_consultations(run, pieces, plan)[0]


@pytest.mark.parametrize("new", NEW)
@pytest.mark.parametrize("job", OLD)
def test_nothing_is_lost_or_leaked_whatever_was_left(job, new):
    """문의·민원에 이어 쓴 글이에요. 앞 항목의 업무·상태·위험과 새 글을 모두 엮어요. 앞 질문은 한 번만 남고, 민감하거나 권한 밖인 글은 답을 쓰는 AI에 가지 않아요."""
    from itertools import product

    from agents.compare import holds

    wrong, old, answers = [], OLD[job], ("inquiry", "complaint")
    # 못 끝낸 항목과 원장님이 못 본 보고는 똑같이 unfinished로 이어져요. 원장님이 본 질문은 답장 카드로 이어지고, 나머지는 끝난 항목이에요.
    for kind, state, risk in product(answers, ("finished", "unseen", "seen"), RISK):
        left = state == "unseen" or state == "seen" and job in answers and risk in ("outside", "urgent")
        body, whole, pieces = _follow(kind, job, [dict(_unseen(old, job=job, **RISK[risk]), unfinished=state == "unseen")] * left, NEW[new])
        urgent, mine, writes, reports = whole.get("urgency") == "urgent", 0, [], []
        for work, span, fields in pieces:
            if fields.get("by_hand") == "urgent":  # 긴급은 글 전체를 맡은 항목만 보고해요(entry.flags)
                fields = dict(fields, urgency="normal", risk_level="normal")
            said, stop = body[slice(*span)], holds.classification(fields)
            closed = bool(stop and stop.skip_worker or fields.get("by_hand"))
            mine += old in said
            if stop and stop.escalate:
                reports.append(old in said)
            if not (closed or fields.get("intent") == "notice" or fields.get("child_info") or work in ("medication", "pickup")):
                writes.append(said)
        alone = urgent and risk != "outside" and job not in answers  # 긴급 보고와 따로 담임에게도 남는 상담·투약·귀가예요
        unreported = state == "unseen" and risk in ("outside", "urgent")
        checks = dict(
            kept=mine == 1 + alone if left else mine <= (urgent or new == "outside"),
            hidden=not any(risk not in ("normal", "uncertain") and old in said or new == "outside" and NEW[new][1] in said for said in writes),
            reported=len(reports) == (1 if urgent else unreported + (new == "outside")) and any(reports) >= unreported,
            level=state != "unseen" or supervisor.LEVEL[whole["risk_level"]] >= supervisor.LEVEL[RISK[risk].get("risk_level", "normal")])
        wrong += [(kind, state, risk, name) for name, good in checks.items() if not good]
    assert not wrong


@pytest.mark.parametrize("selected,actual,job", [("inquiry", "consultation", "consultation"),
                                                  ("consultation", "inquiry", "inquiry"),
                                                  ("complaint", "inquiry", "complaint")])
def test_wrong_request_type_does_not_add_a_blank_review(selected, actual, job):
    question = "[TEST] 만나서 얘기해요." if actual == "consultation" else "[TEST] 준비물이 뭐예요?"
    _, pieces = requests.mixed_items(selected, question, dict(items=[dict(
        work_type=actual, quote=question, intent="ask", out_of_scope_kind=None)]))
    assert [(j, span, f.get("by_hand")) for j, span, f in pieces] == [(job, (0, len(question)), None)]


@pytest.mark.parametrize("last,intent", [("[TEST] 고맙습니다.", "notice"), ("[TEST] 도시락도 싸나요?", "ask")])
def test_consultation_asked_earlier_is_left_to_the_teacher_when_the_next_message_is_about_something_else(last, intent):
    """상담은 새 글이 오면 앞서 만든 시간 카드가 닫힌다. 새 글에 상담 이야기가 없어도 담임이 볼 항목을 남긴다."""
    body = supervisor.Dialogue([dict(id=1, body="화요일 오후 2시가 좋겠어요."), dict(id=2, body=last)], divided=1, reread=True)
    _, pieces = requests.mixed_items("consultation", body, dict(items=[dict(
        work_type="inquiry", quote=last, intent=intent, out_of_scope_kind=None)]))
    assert [(job, body[slice(*span)], f.get("by_hand")) for job, span, f in pieces] == [
        ("inquiry", last, None), ("consultation", last, "mismatch")]
