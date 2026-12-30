"""[TEST] 받은함 글과 확인을 기다리는 일의 화면. 서버 응답은 시험이 정해 준 모양을 쓴다."""

import re
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from tests.integration.api.card_list_fixture import card_list

from app import backend
from app.mock import store
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

CARD = str(uuid4())
AT = "2026-12-18T15:0{}:00+09:00"


def card(**over):
    base = dict(id=CARD, kind="reply_draft", status="pending", is_closed=False, version=1, summary="", draft={"text": ""}, check_result=None)
    return dict(card=dict(base, **over), request=dict(id=str(uuid4()), type="inquiry", status="awaiting_review",
                                                      risk_level="normal", child_name="하늘"),
                messages=[dict(id=1, sender_type="user", sender_role="parent", body="[TEST] 문의", created_at=AT.format(0))],
                evidence=[], warnings=[], parent_choices=[], timeline=[])


@pytest.fixture(params=[390, 1280])
def thread(request, web, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    page.set_viewport_size({"width": request.param, "height": 844})

    def show(data, path=f"/teacher/inbox/{CARD}"):
        page.route(re.compile(rf"/api/v1/cards/{CARD}$"), lambda r: r.fulfill(json=data))
        open_page("teacher", path)
        return page

    return show


def test_every_reason_for_an_empty_draft_is_shown(thread):
    data = card(check_result={"passed": False, "issues": [
        {"field": "출처", "problem": "[TEST] 첫째 까닭이에요."}, {"field": "날짜", "problem": "[TEST] 둘째 까닭이에요."}]})
    page = thread(data)
    page.get_by_text("답장을 직접 써 주세요.").wait_for()
    body = page.locator("main").last.inner_text()
    assert "첫째 까닭" in body and "둘째 까닭" in body


def test_missing_reason_is_not_made_up(thread):
    page = thread(card())
    page.get_by_text("답장을 직접 써 주세요.").wait_for()
    assert "원 자료에서 답을 찾지 못해" not in page.locator("body").inner_text()


def test_history_has_no_codes(thread):
    data = card(draft={"text": "[TEST] 초안"}, check_result={"passed": True, "issues": []})
    codes = ["created", "assigned", "held", "resumed", "escalated", "message_added", "info_requested", "booked", "brand_new_code"]
    data["timeline"] = [dict(id=i, action=a, actor_type="system", agent_name=None, detail={}, created_at=AT.format(i), card_id=None)
                        for i, a in enumerate(codes)]
    data["timeline"].append(dict(data["timeline"][0], id=9, card_id=CARD))
    page = thread(data)
    page.get_by_text(re.compile("처리 과정")).click()
    page.get_by_text("처리 기록", exact=True).wait_for()
    assert page.get_by_text("보호자 글 받음", exact=True).count() == 1 and page.get_by_text("받은함에 올림", exact=True).count() == 1
    assert not re.search(r"[a-z]+_[a-z]+|\b(assigned|held|resumed|escalated|booked)\b", page.locator("body").inner_text())


def test_conflict_reloads_and_keeps_the_written_answer(thread):
    data = card(draft={"text": "[TEST] 초안"}, check_result={"passed": True, "issues": []})
    page = thread(data)
    versions = []

    def decide(route):
        versions.append(route.request.post_data_json["version"])
        if len(versions) == 1:
            data["card"]["version"] = 2
            return route.fulfill(status=409, json={"error": {"code": "CARD_VERSION_CONFLICT", "message": "바뀌었어요."}})
        return route.fulfill(json={})

    page.route("**/cards/*/decisions", decide)
    box = page.get_by_label("답장 내용")
    box.fill("[TEST] 고쳐 쓴 답")
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("그 사이 글이 바뀌어서 새로 불러왔어요", exact=False).wait_for()
    assert box.input_value() == "[TEST] 고쳐 쓴 답"
    page.wait_for_timeout(300)
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("보호자에게 보냈어요", exact=True).wait_for()
    assert versions == [1, 2]


def test_uncertain_inquiry_is_judged_before_answering(thread):
    data = card(draft={"text": "[TEST] 초안", "risk_reason": "[TEST] 다친 일인지 분명하지 않아요."})
    data["request"]["risk_level"] = "uncertain"
    page = thread(data)
    page.get_by_text("일반인지 긴급인지 정해 주세요.").wait_for()
    assert page.get_by_text("다친 일인지 분명하지 않아요", exact=False).is_visible()
    assert not page.get_by_label("답장 내용").count()
    assert page.get_by_role("button", name="일반으로").is_visible() and page.get_by_role("button", name="긴급으로").is_visible()


def test_reported_uncertain_letter_waits_for_the_director(thread):
    """원장님께 올라간 글은 원장님이 긴급인지 정한다. 지시가 오면 선생님 차례로 돌아와 그때 정한다"""
    data = card(draft={"text": ""})
    data["request"].update(risk_level="uncertain", status="escalated")
    page = thread(data)
    page.get_by_text("원장님 지시를 기다리고 있어요.").wait_for()
    assert not page.get_by_label("답장 내용").count() and not page.get_by_role("button", name="일반으로").count()


@pytest.mark.parametrize("status,request_status,words", [
    ("on_hold", "on_hold", "보류한 글이에요."), ("on_hold", "awaiting_review", "보류해 둔 글이에요."),
    ("unassigned", "awaiting_review", "원장님이 담당을 정하면 그 선생님이 답장을 보낼 수 있어요")])
def test_stopped_letter_has_no_send_box(thread, status, request_status, words):
    data = card(status=status, draft={"text": "[TEST] 초안"})
    data["request"]["status"] = request_status
    page = thread(data)
    page.get_by_text(words).wait_for()
    assert not page.get_by_label("답장 내용").count()
    # 보류를 풀 수 있는 것은 글과 요청이 함께 보류일 때뿐(서버 resume 규칙)
    assert page.get_by_role("button", name="지금 다시 보기").count() == (request_status == "on_hold")


def test_cards_without_a_parent_letter_open_their_own_screen(thread):
    rows = [dict(id=str(uuid4()), kind=kind, status="pending", status_label="확인 필요", child_name=None, request_type=None,
                 title=title, is_urgent=False, inbox_filter="needs_review", teacher_tab=tab, home_tab=None, is_closed=False) for kind, title, tab in (("daily_note", "반 알림장 확인", None), ("rule_proposal", "[TEST] 규칙", "needs_review"))]
    page = thread(card(), "/teacher/checks")
    judges = [dict(rows[0], id=str(uuid4()), kind="reply_draft", request_type="inquiry", title=f"[TEST] 정할 글 {i}", version=1, inbox_filter="uncertain", teacher_tab="needs_review", home_tab="ask", risk_level="uncertain") for i in range(3)]

    def cards(route):
        url = route.request.url
        items = [*judges, rows[1]] if "queue=teacher_now" in url else judges if "filter=uncertain" in url else rows[:1] if "kind=daily_note" in url else []
        return route.fulfill(json=card_list(items,summary=dict(teacher_now=4),counts=dict(needs_review=2,uncertain=3)))

    page.route(re.compile(r"/api/v1/cards\?"), cards)
    page.route(re.compile(r"/api/v1/cards/[0-9a-f-]{36}$"), lambda r: r.fulfill(json=card(
        kind=next((x["kind"] for x in rows if r.request.url.endswith(x["id"])), "reply_draft"))))
    page.goto("http://localhost/teacher/inbox")
    page.get_by_text("[TEST] 규칙", exact=True).wait_for()
    assert "답장 확인" not in page.locator("body").inner_text()
    # 반 알림장 확인은 받은함에 두지 않고 알림장 확인 화면에서만 한다. 규칙 제안은 받은함에서 제 화면을 연다
    assert not page.get_by_text("반 알림장 확인", exact=True).count()
    assert [x.get_attribute("href") for x in page.locator("a.rrow").all()] == [f"/teacher/inbox/{rows[1]['id']}"]
    # 세 탭 밖에 있던 긴급인지 정할 글은 선생님 차례 맨 위 '먼저 정할 글'로 들어오고, 탭 숫자에도 함께 센다(알림장 몫은 뺀다)
    page.get_by_text("먼저 정할 글 3", exact=True).wait_for()
    page.get_by_role("tab", name=re.compile(r"선생님 차례\s*4$")).wait_for()
    page.locator("a.rrow").click()
    page.get_by_role("heading", name="답변 규칙 제안").wait_for()
    if directory := os.getenv("REVIEW_SHOTS"):
        page.screenshot(path=Path(directory) / f"rule-{page.viewport_size['width']}.png", animations="disabled")
    assert not page.get_by_label("답장 내용").count()
    page.goto(f"http://localhost/teacher/inbox/{rows[0]['id']}")
    page.wait_for_url(re.compile("/teacher/notes"))


def open_review(page, item, place="받은함"):
    """처리할 화면이 따로 없는 확인은 홈 AI 현황의 줄에서 아래 창으로 연다"""
    page.route("**/staff/reviews?*", lambda r: r.fulfill(json=dict(items=[item], total=1, page=1, size=100)))
    page.goto("http://localhost/teacher/home")
    page.get_by_role("region", name="AI 현황").get_by_role("button", name=re.compile(f"^{place}")).click()
    return page.get_by_role("dialog", name="선생님 확인")


def test_waiting_list_shows_the_written_reason(thread):
    item = dict(id="r1", version=1, kind="needs_info", reason="H8 · [TEST] 원문", hold_codes=["H8"], reason_note="투약 시간 칸이 비어 있어요",
                child_name="하늘", request_preview=None, event_check=None, allowed_actions=["confirm"],
                target=dict(work_type="medication", source_kind="request", source_id="x", card_id=None,
                            daily_note_id=None, consultation_note_id=None))
    page = thread(card(), "/teacher/notices")
    open_review(page, item).get_by_text("투약 시간 칸이 비어 있어요. 최종 결정은 담당자가 직접 해 주세요.", exact=True).wait_for()
    assert "원문" not in page.locator("body").inner_text()


@pytest.mark.parametrize("saved", ["edited", "same"])
def test_letter_sends_only_what_the_server_accepts(thread, saved):
    data = card(draft={"text": "[TEST] 초안"}, check_result={"passed": False, "issues": [{"field": "날짜", "problem": "[TEST] 날짜가 달라요."}]})
    report = card(id=str(uuid4()), kind="director_report")
    page = thread(data)
    page.route(re.compile(rf"/api/v1/cards/{report['card']['id']}$"), lambda r: r.fulfill(json=report))
    sent = []
    page.route("**/cards/*/decisions", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={}))[-1])
    page.get_by_text("날짜가 달라요", exact=False).wait_for()
    send = page.get_by_role("button", name="보내기", exact=True)
    page.get_by_role("button", name="초안 고쳐 쓰기").click()
    assert not send.count() and not sent
    if saved == "edited":
        page.get_by_label("답장 내용").fill("[TEST] 고친 답")
        send.click()
        page.get_by_text("보호자에게 보냈어요", exact=True).wait_for()
        assert sent == [dict(version=1, decision="edit_approve", edited_content=dict(text="[TEST] 고친 답"))]
    page.goto(f"http://localhost/teacher/inbox/{report['card']['id']}")
    page.get_by_text("원장님이 확인하는 글이에요", exact=False).wait_for()
    assert not page.get_by_label("답장 내용").count() and not send.count()


@pytest.mark.parametrize("request_,words", [(dict(status="escalated"), "원장님 지시를 기다리고 있어요"),
                                            (dict(risk_level="uncertain"), "일반인지 긴급인지 정해 주세요")])
def test_letter_the_server_holds_cannot_be_sent(thread, request_, words):
    data = card(draft={"text": "[TEST] 초안"})
    data["request"].update(request_)
    page = thread(data)
    page.get_by_text(words, exact=False).first.wait_for()
    assert not page.get_by_label("답장 내용").count() and not page.get_by_role("button", name="보내기", exact=True).count()


def test_note_check_shows_every_reason_and_reloads_on_conflict(thread):
    page = thread(card(), "/teacher/checks")
    child, version = str(uuid4()), [1]
    page.route("**/classrooms/*/children", lambda r: r.fulfill(json=dict(items=[dict(id=child, display_name="하늘")])))
    page.route(re.compile(r"/api/v1/daily-notes\?"), lambda r: r.fulfill(json=dict(total=1, page=1, size=100, items=[dict(
        id=CARD, child_id=child, status="needs_check", version=version[0], content=dict(items=[]),
        open_checks=[dict(id="a", problem="[TEST] 약 먹은 시각을 확인해 주세요."), dict(id="b", problem="[TEST] 낮잠 시간이 비어 있어요.")])])))
    sent = []

    def patch(r):
        sent.append(r.request.post_data_json["version"])
        version[0] = 2
        r.fulfill(status=409, json=dict(error=dict(code="CARD_VERSION_CONFLICT", message="[TEST] 그 사이 바뀌었어요.")))

    page.route(f"**/daily-notes/{CARD}", patch)
    page.goto("http://localhost/teacher/notes/check")
    row = page.get_by_role("region", name="아이별 확인 사유")
    row.get_by_text("약 먹은 시각을 확인해 주세요.", exact=False).wait_for()
    row.get_by_role("button", name=re.compile("하늘")).click()
    assert row.get_by_text("낮잠 시간이 비어 있어요.", exact=False).is_visible()
    with page.expect_response(re.compile(r"/api/v1/daily-notes\?")):
        row.get_by_role("button", name="확인했어요").click()
    row.get_by_text("새로 불러왔어요", exact=False).wait_for()
    page.wait_for_timeout(300)
    with page.expect_request(f"**/daily-notes/{CARD}"):
        row.get_by_role("button", name="확인했어요").click()
    assert sent == [1, 2]


def consult(note, *, start=-120, end=-90, expected=None):
    """상담 하나와 그 기록. 시각은 지금부터 몇 분 뒤인지로 적는다."""
    at = lambda m: (datetime.now(timezone.utc) + timedelta(minutes=m)).isoformat()  # noqa: E731
    rid, bid = str(uuid4()), str(uuid4())
    detail = dict(request=dict(id=rid, title="[TEST] 상담", type="consultation", status="sent_or_booked", status_label="확정"),
                  consultation=dict(booking=dict(id=bid, room="[TEST] 상담실", mode="in_person", period=dict(start=at(start), end=at(end)),
                                                 expected_end_at=expected and at(expected))), messages=[], timeline=[])
    return rid, bid, detail, note and dict(note, id=str(uuid4()), booking_id=bid, created_at=at(-60), confirmed_at=None)


def open_consult(page, rid, bid, detail, note):
    page.route(re.compile(rf"/api/v1/requests/{rid}$"), lambda r: r.fulfill(json=detail))
    page.route(f"**/consultations/{bid}/note", lambda r: r.fulfill(json=note) if note else r.fulfill(status=404, json={"error": {"code": "NOT_FOUND"}}))
    page.goto(f"http://localhost/teacher/consults/{rid}")


def test_failed_summary_shows_the_text_and_a_place_to_write(thread):
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(dict(status="failed", content=None, failure_reason="받아쓰기는 마쳤는데 요약을 만들지 못했어요.",
                                          ai_original=dict(transcript="[TEST] 받아쓴 글이에요.", content=None)))
    open_consult(page, rid, bid, detail, note)
    page.get_by_text("받아쓴 글을 보고 기록을 직접 적어 주세요").wait_for()
    assert page.get_by_text("[TEST] 받아쓴 글이에요.").is_visible() and page.get_by_text("요약을 만들지 못했어요", exact=True).is_visible()
    page.get_by_label("요약").fill("[TEST] 직접 적은 요약")
    assert page.get_by_role("button", name="확정", exact=True).is_enabled()


def test_failure_has_no_developer_words(thread):
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(dict(status="failed", content=None, ai_original=None,
                                          failure_reason="음성 분석 실패: TimeoutError. 음성을 다시 올려 주세요."))
    open_consult(page, rid, bid, detail, note)
    page.get_by_text("녹음을 기록으로 정리하지 못했어요", exact=False).wait_for()
    assert "TimeoutError" not in page.locator("body").inner_text()


def test_extended_consult_is_not_shown_as_finished(thread):
    page = thread(card(), "/teacher/checks")
    open_consult(page, *consult(None, start=-40, end=-10, expected=20))
    page.get_by_text("지금 상담 시간이에요").wait_for()
    assert not page.get_by_text("상담을 마쳤어요").count()
    ends = datetime.now(timezone(timedelta(hours=9))) + timedelta(minutes=20)
    assert re.search(rf"~ {ends:%H}:\d\d", page.locator(".hd .sub").inner_text())


STAYS = "확인했어요. 아직 풀리지 않은 것이 있어 남아 있어요. 원래 화면에서 이어서 처리해 주세요."
GOES_ON = "확인했어요. 이어서 처리할 수 있어요."


@pytest.mark.parametrize("held", [True, False])
def test_review_that_stays_after_confirming_says_so(web, held):
    from app.modules.orchestration.interfaces import HoldCode
    from tests.integration.api.test_a_review_api import prepare

    page, open_page, *_ = web
    prepare("photo", **(dict(hold=HoldCode.PHOTO_CONSENT) if held else {}))
    open_page("teacher", "/teacher/home")
    page.get_by_role("region", name="AI 현황").get_by_role("button", name=re.compile("^사진")).click()
    sheet = page.get_by_role("dialog", name="선생님 확인")
    sheet.get_by_role("button", name="확인하고 계속").click()
    sheet.get_by_text(STAYS if held else GOES_ON, exact=True).wait_for()
    assert not sheet.get_by_text(GOES_ON if held else STAYS, exact=True).count()


@pytest.mark.parametrize("held", [True, False])
def test_letter_says_when_the_confirmed_check_stays(thread, held):
    data = card(kind="consult_slots", draft={})
    data["request"]["type"] = "consultation"
    data["parent_choices"] = [dict(slot_id=7, period=dict(start=AT.format(0), end=AT.format(1)), room="햇살방", chosen_at=AT.format(0))]
    page = thread(data, "/teacher/notices")
    me = page.evaluate("JSON.parse(sessionStorage.getItem('yuchion.user')).id")
    mine = dict(id=CARD, kind="consult_slots", version=1, assignee=dict(id=me,display_name="별빛반 선생님",role="teacher"), parent_choice_count=1, request_type="consultation", inbox_filter="uncertain", teacher_tab="needs_review", home_tab="ask", is_closed=False)
    left = [dict(id="r1", version=1, kind="consult_slots", reason="H4", child_name="하늘", allowed_actions=["confirm", "recheck"],
                 target=dict(work_type="consultation", source_kind="request", source_id="x", card_id=CARD))]
    listed = lambda items: dict(items=items, total=len(items), page=1, size=100, counts={})  # noqa: E731
    page.route("**/staff/reviews?*", lambda r: r.fulfill(json=listed(left)))
    page.route(re.compile(r"/api/v1/cards\?"), lambda r: r.fulfill(json=card_list([mine],summary=dict(teacher_now=1))))
    page.route("**/staff/reviews/r1/decisions", lambda r: (left.clear() if not held else left[0].update(version=2, allowed_actions=["recheck"]), r.fulfill(json={})))
    page.goto(f"http://localhost/teacher/inbox/{CARD}")
    page.get_by_role("button", name="확인하고 계속").click()
    page.get_by_text(STAYS if held else GOES_ON, exact=True).wait_for()


def test_followup_comes_before_confirm_in_the_new_checks(thread):
    """확인을 먼저 누르면 후속 요청을 만들 수 없다. 만들 수 있는 동안에는 그 단추가 앞이고 그 까닭도 보인다."""
    row = dict(id=str(uuid4()), version=1, kind="reply_draft", reason="검토해 주세요", child_name="하늘", request_preview="[TEST] 문의와 상담",
               target=dict(card_id=None, work_type="inquiry", source_kind="request", source_id=str(uuid4())),
               allowed_actions=["confirm", "recheck", "create_followup"], confirm_resolves=True)
    sheet = open_review(thread(card(), "/teacher/notices"), row)
    sheet.get_by_text("확인만 하면 후속 요청을 만들 수 없어요.", exact=True).wait_for()
    names = [x for x in sheet.locator(".btn").all_text_contents() if x in ("후속 요청 만들기", "확인하고 계속")]
    assert names == ["후속 요청 만들기", "확인하고 계속"]
    assert "pri" in sheet.get_by_role("button", name="후속 요청 만들기", exact=True).get_attribute("class")


def test_teacher_sees_every_cancellation_with_time(thread):
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=2880, end=2910)
    row = dict(booking_id=bid, period={"start": "2027-01-05T14:00:00+09:00", "end": "2027-01-05T14:30:00+09:00"}, mode="in_person")
    detail["consultation"]["cancellations"] = [
        dict(row, id=1, reason="[TEST] 첫 이유", cancelled_by="teacher", cancelled_at="2026-12-20T09:30:00+09:00", rescheduled=True),
        dict(row, id=2, reason="[TEST] 둘째 이유", cancelled_by="parent", cancelled_at="2026-12-21T10:15:00+09:00", rescheduled=False)]
    detail["request"].update(status="rejected", status_label="취소함")
    detail["consultation"]["booking"] = None
    open_consult(page, rid, bid, detail, note)
    box = page.get_by_label("취소·변경 기록")
    box.wait_for()
    text = box.inner_text()
    assert "[TEST] 첫 이유" in text and "[TEST] 둘째 이유" in text and "09:30" in text and "10:15" in text
    assert "보호자가 취소했어요" in text and page.get_by_text("보호자가 취소한 상담이에요").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_consult_waiting_for_a_time_is_named_so_in_ask(thread):
    page = thread(card(), "/teacher/checks")
    row = dict(id=CARD, kind="consult_slots", status="pending", status_label="확인 필요", child_name="하늘", request_type="consultation", title="[TEST] 상담", inbox_filter="needs_review", teacher_tab="needs_review", home_tab="ask", is_closed=False)
    page.route(re.compile(r"/api/v1/cards\?"), lambda r: r.fulfill(json=card_list([row],summary=dict(teacher_now=1))))
    page.route("**/api/v1/staff/ask", lambda r: r.fulfill(json=dict(answer="위의 '상담 준비' 버튼에서 바로 볼 수 있어요.", evidence=[],
                                                                    conflict=False, actions=[], task_keys=["consult"], display_answer="")))
    page.goto("http://localhost/teacher/ask")
    page.get_by_role("button", name=re.compile("^상담 요청 확인해 줘")).click()
    page.get_by_role("button", name="보내기", exact=True).click()
    page.get_by_text("보호자가 고른 시간을 확정해 주세요", exact=True).wait_for()


STAGES = [("awaiting_review", ["chosen_by_parent"], "시간 확정"), ("awaiting_review", [], "확인 필요"),
          ("needs_info", ["proposed"], "보호자가 고르는 중"), ("needs_info", [], "보호자 답 기다림"),
          ("on_hold", ["proposed"], "보류"), ("escalated", [], "원장님 확인 중"),
          ("received", [], "후보 고르는 중")]


def test_each_unbooked_consult_says_where_it_is(thread):
    page = thread(card(), "/teacher/checks")
    items = []
    for n, (status, slots, _) in enumerate(STAGES):
        rid, _, detail, _ = consult(None)
        detail["request"].update(status=status, title=f"[TEST] 상담 {n}")
        detail["consultation"] = dict(booking=None, slots=[dict(id=i, room="", status=s, period=dict(start=AT.format(0), end=AT.format(1)))
                                                           for i, s in enumerate(slots)])
        items.append(dict(detail["request"], child_name="하늘", updated_at=AT.format(0)))
        page.route(re.compile(rf"/api/v1/requests/{rid}$"), (lambda d: lambda r: r.fulfill(json=d))(detail))
    page.route(re.compile(r"/api/v1/requests\?type=consultation"), lambda r: r.fulfill(json=dict(items=items)))
    page.goto("http://localhost/teacher/consults")
    for n, (*_, words) in enumerate(STAGES):
        row = page.locator("a.rrow", has_text=f"[TEST] 상담 {n}")
        row.get_by_text(words, exact=True).wait_for()
    assert page.get_by_text("시간 확정", exact=True).count() == 1
    page.goto(f"http://localhost/teacher/consults/{items[5]['id']}")
    page.get_by_text("원장님이 확인하고 있어요").wait_for()


# 화상 방을 열기 전에 카메라·마이크를 먼저 묻는다. 시험 브라우저엔 장치가 없어 허용·거부를 흉내 낸다
MEDIA_OK = "() => { navigator.mediaDevices.getUserMedia = async () => ({getTracks: () => []}) }"
MEDIA_DENIED = "() => { navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('[TEST]', 'NotAllowedError') } }"
MEDIA_NO_CAMERA = ("() => { window.asked = []; navigator.mediaDevices.getUserMedia = async (c) => { window.asked.push(!!c.video);"
                   " if (c.video) throw new DOMException('[TEST]', 'NotFoundError'); return {getTracks: () => []} } }")


def test_video_room_waits_for_camera_permission(thread):
    """허용하기 전엔 방(Jitsi)을 열지 않는다. 열면 Jitsi가 먼저 카메라를 찾다 영어 오류 창을 띄운다"""
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=-5, end=25)
    detail["consultation"]["booking"]["mode"] = "video"
    joins = []
    page.route(f"**/consultations/{bid}/join", lambda r: (joins.append(1), r.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION"}}))[1])
    open_consult(page, rid, bid, detail, note)
    page.evaluate(MEDIA_DENIED)
    page.get_by_role("button", name="화상 들어가기").click()
    page.get_by_text("마이크를 쓸 수 없어요", exact=False).wait_for()
    assert joins == []
    page.evaluate(MEDIA_OK)
    page.get_by_role("button", name="화상 들어가기").click()
    page.get_by_text("지금은 들어갈 수 없어요").wait_for()
    assert joins == [1]


def test_pc_without_camera_enters_with_microphone_only(thread):
    """카메라가 없는 교실 PC(NotFoundError)는 마이크만으로 다시 묻고 들어간다"""
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=-5, end=25)
    detail["consultation"]["booking"]["mode"] = "video"
    joins = []
    page.route(f"**/consultations/{bid}/join", lambda r: (joins.append(1), r.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION"}}))[1])
    open_consult(page, rid, bid, detail, note)
    page.evaluate(MEDIA_NO_CAMERA)
    page.get_by_role("button", name="화상 들어가기").click()
    page.get_by_text("지금은 들어갈 수 없어요").wait_for()
    assert joins == [1] and page.evaluate("window.asked") == [True, False]


def test_blocked_video_room_can_be_checked_again(thread):
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=-5, end=25)
    detail["consultation"]["booking"]["mode"] = "video"
    page.route(f"**/consultations/{bid}/join", lambda r: r.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION"}}))
    open_consult(page, rid, bid, detail, note)
    page.evaluate(MEDIA_OK)
    page.get_by_role("button", name="화상 들어가기").click()
    page.get_by_text("지금은 들어갈 수 없어요").wait_for()
    detail["consultation"]["booking"]["mode"] = "in_person"
    page.get_by_role("button", name="상담 다시 확인하기").click()
    page.get_by_text("대면으로 상담해요", exact=False).first.wait_for()


def test_later_video_consult_says_which_day_it_opens(thread):
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=3 * 1440 + 30, end=3 * 1440 + 60)
    detail["consultation"]["booking"]["mode"] = "video"
    open_consult(page, rid, bid, detail, note)
    opens = datetime.now(timezone(timedelta(hours=9))) + timedelta(minutes=3 * 1440 + 20)
    page.get_by_text(re.compile(rf"^{opens.month}월 {opens.day}일 \(.\) .*부터 들어갈 수 있어요")).wait_for()
    page.get_by_text("3일 남았어요", exact=True).wait_for()


def test_consult_card_shows_what_came_before(thread):
    """상담 카드만 봐도 앞 신청 글·취소 이유, 시간을 바꾼 이유와 원래 시간, '맞는 시간 없음'으로 적은 글이 보인다(12/24 QA)."""
    data = card(kind="consult_slots")
    data["request"].update(type="consultation", status="needs_info")
    moved = dict(id=2, booking_id=str(uuid4()), period=dict(start="2026-12-29T16:00:00+09:00", end="2026-12-29T16:30:00+09:00"), mode="in_person",
                 reason="[TEST] 그날 회식이 잡혀서요", cancelled_by="parent", cancelled_at=AT.format(1), rescheduled=True)
    ended = dict(moved, id=1, reason="[TEST] 개학 뒤 다시 잡고 싶어요", cancelled_by="teacher", rescheduled=False)
    data.update(cancellations=[moved], parent_wish=dict(text="[TEST] 수요일 4시요 그때밖에 안돼요", at=AT.format(2)),
                previous_request=dict(id=str(uuid4()), type="consultation", body="[TEST] 아이가 친구랑 자꾸 싸워요", created_at=AT.format(0),
                                      cancellations=[ended]))
    page = thread(data)
    box = page.get_by_label("지금까지 상담 이야기")
    box.wait_for()
    text = box.inner_text()
    for words in ("앞서 신청한 상담 · 12월 18일 (금)", "“[TEST] 아이가 친구랑 자꾸 싸워요”", "선생님이 취소했어요 · 원래 12월 29일 (화) 16:00~16:30 · 이유: [TEST] 개학 뒤 다시 잡고 싶어요",
                  "보호자가 시간을 바꾸기로 했어요", "원래 12월 29일 (화) 16:00~16:30 · 이유: [TEST] 그날 회식이 잡혀서요",
                  "보호자가 맞는 시간이 없다고 했어요 · 12월 18일 15:02", "“[TEST] 수요일 4시요 그때밖에 안돼요”"):
        assert words in text, (words, text)
    page = thread(card())
    page.get_by_text("[TEST] 문의").first.wait_for()
    assert not page.get_by_label("지금까지 상담 이야기").count()


def test_teacher_can_reschedule_instead_of_cancelling(thread):
    """선생님도 확정 상담을 취소만 하지 않고 '시간 다시 잡기'로 보호자에게 새 후보를 보낼 수 있다. 이유는 비어 있고 꼭 써야 한다."""
    page = thread(card(), "/teacher/checks")
    rid, bid, detail, note = consult(None, start=24 * 60, end=24 * 60 + 30)
    page.route(f"**/consultations/{bid}/cancel", lambda r: r.fulfill(
        json=dict(booking=dict(id=bid, status="cancelled"), request=dict(id=rid, status="needs_info", status_label="시간 다시 고르는 중"))))
    open_consult(page, rid, bid, detail, note)
    page.get_by_role("button", name="시간 다시 잡기").click()
    page.get_by_text("시간을 다시 잡을까요?").wait_for()
    box = page.locator("textarea")
    assert box.input_value() == ""
    box.fill("[TEST] 개학 뒤 편하신 시간으로 다시 잡고 싶어요")
    with page.expect_request(f"**/consultations/{bid}/cancel") as sent:
        page.get_by_role("button", name="다시 잡기", exact=True).click()
    assert sent.value.post_data_json == {"reason": "[TEST] 개학 뒤 편하신 시간으로 다시 잡고 싶어요", "reschedule": True}


@pytest.mark.parametrize("mode,shown", [("video", "화상 · 보호자가 화상으로 신청했어요"), (None, "햇살방 · 대면")])
def test_parent_chosen_consult_mode_shows_before_booking(thread, mode, shown):
    """보호자가 화상으로 신청했으면 확정 전 시간 줄에 '화상'이 보인다(확정하면 서버가 신청한 방식으로 잡는다)"""
    data = card(kind="consult_slots", draft={})
    data["request"].update(type="consultation", status="awaiting_review")
    data.update(requested_mode=mode, parent_choices=[dict(slot_id=7, period=dict(start=AT.format(0), end=AT.format(1)), room="햇살방",
                                                       chosen_at=AT.format(0), hold_expires_at=AT.format(1))])
    page = thread(data)
    page.get_by_role("radiogroup", name="보호자가 고른 시간").get_by_text(shown, exact=True).wait_for()


def test_teacher_alerts_say_which_child_and_which_letter(thread):
    """선생님 알림이 "새 카드가 왔어요"만 줄줄이 뜨던 것: 줄마다 아이·종류·보호자 글 첫 줄이 보인다(12/24 QA)."""
    page = thread(card(), "/teacher/checks")
    row = dict(kind="new_card", title="새 카드가 왔어요", body=None, subject_type=None, subject_id=None, read_at=None,
               deliver_after=AT.format(0))
    page.route(re.compile(r"/api/v1/notifications\?"), lambda r: r.fulfill(json={"total": 3, "items": [
        dict(row, id=1, request_id=str(uuid4()), child_name="하늘", request_type="inquiry", request_title="[TEST] 내일 준비물이 뭐예요"),
        dict(row, id=2, request_id=str(uuid4()), child_name="바다", request_type="medication", request_title="[TEST] 감기약 5ml 부탁드려요"),
        dict(row, id=3, kind="reassigned", title="요청이 배정됐어요", request_id=None, child_name=None, request_type=None, request_title=None)]}))
    page.goto("http://localhost/teacher/notifications")
    rows = page.get_by_role("button", name=re.compile("새 카드가 왔어요|요청이 배정됐어요"))
    rows.first.wait_for()
    texts = [rows.nth(i).inner_text() for i in range(rows.count())]
    assert "하늘 · 문의 · “[TEST] 내일 준비물이 뭐예요”" in texts[0], texts
    assert "바다 · 투약 · “[TEST] 감기약 5ml 부탁드려요”" in texts[1], texts
    assert "·" not in texts[2].split("\n")[0], texts


def test_open_inbox_shows_a_letter_that_arrives_later(thread):
    """받은함을 켜 둔 채로도 새 글이 보인다. 메뉴 숫자만 늘고 목록이 그대로면 선생님이 새 글을 놓친다."""
    rows = [dict(id=str(uuid4()), kind="reply_draft", status="pending", status_label="확인 필요", child_name="하늘", request_type="inquiry",
                 title=f"[TEST] {n} 글", is_urgent=False, version=1, inbox_filter="needs_review", teacher_tab="needs_review", home_tab="send", is_closed=False) for n in ("먼저 온", "나중에 온")]
    arrived, broken = [1], []
    page = thread(card(), "/teacher/checks")

    def cards(route):
        if broken:
            return route.fulfill(status=503, json={"error": {"code": "UPSTREAM_UNAVAILABLE", "message": "[TEST]"}})
        items = rows[:arrived[0]] if "queue=teacher_now" in route.request.url else []
        return route.fulfill(json=card_list(items,summary=dict(teacher_now=arrived[0]),size=20,counts=dict(needs_review=arrived[0])))

    page.route(re.compile(r"/api/v1/cards\?"), cards)
    page.goto("http://localhost/teacher/inbox")
    page.get_by_text("[TEST] 먼저 온 글").wait_for()
    assert not page.get_by_text("[TEST] 나중에 온 글").count()
    arrived[0] = 2
    page.get_by_text("[TEST] 나중에 온 글").wait_for(timeout=25_000)
    broken.append(1)  # 잠깐 끊겨도 보이던 목록을 지우지 않는다
    page.wait_for_timeout(17_000)
    assert page.get_by_text("[TEST] 먼저 온 글").is_visible() and page.get_by_text("[TEST] 나중에 온 글").is_visible()


def test_open_letter_shows_what_the_parent_adds_and_keeps_my_reply(thread):
    data = card(draft={"text": "[TEST] 초안"})
    page = thread(data)
    page.get_by_label("답장 내용").fill("[TEST] 쓰던 답장")
    data["messages"].append(dict(id=2, sender_type="user", sender_role="parent", body="[TEST] 덧붙인 말", created_at=AT.format(1)))
    page.get_by_text("[TEST] 덧붙인 말").wait_for(timeout=25_000)
    assert page.get_by_label("답장 내용").input_value() == "[TEST] 쓰던 답장"


def test_director_card_has_no_teacher_only_words_or_links(web, monkeypatch):
    """원장님이 여는 긴급 카드에는 원장님께 알렸다는 말과 선생님 화면으로 가는 링크가 없다."""
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    data = card(is_urgent=True, draft={"text": "", "risk_reason": "[TEST] 많이 부었다고 알림"})
    data["request"].update(risk_level="urgent", status="escalated",
                           source_note=dict(note_id=str(uuid4()), note_date=datetime.now(timezone(timedelta(hours=9))).date().isoformat()))
    page.route(re.compile(rf"/api/v1/cards/{CARD}$"), lambda r: r.fulfill(json=data))
    open_page("director", f"/director/inbox/{CARD}")
    page.get_by_text("초안 없이 바로 올라온 카드예요.", exact=False).wait_for()
    body = page.locator("body").inner_text()
    assert "알림장에 대한 답장" in body and "원장님께도 함께 알렸어요" not in body
    assert not page.locator('a[href^="/teacher/"]').count()
