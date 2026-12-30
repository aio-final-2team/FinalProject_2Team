"""[TEST] 가상 응답만 써서 미전송 돌봄 칸을 390·1280에서 직접 눌러 확인해요."""

from tests.integration.api.parent_confirm import send_button, chat_send

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[3]
DIST = ROOT / "apps/web/dist"


@pytest.fixture(params=[390, 1280])
def scene(request):
    pw = pytest.importorskip("playwright.sync_api")
    if not (DIST / "index.html").exists():
        pytest.skip("apps/web 빌드 필요")
    with pw.sync_playwright() as runner:
        browser = runner.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": request.param, "height": 1000}, reduced_motion="reduce")
        page.set_default_timeout(5000)
        user = dict(id="parent-test", org_id="org-test", role="parent", display_name="[TEST] 보호자",
                    classroom_ids=[], consents_complete=True)
        kids = [dict(id=f"child-{n}", display_name=f"[TEST] 아이{n}") for n in (1, 2)]
        state = dict(kind="pickup", care={}, look=[], asked=[], notes=[], asks=[], replies=[], detail={}, messages=[], writes=[], errors=[])
        page.on("pageerror", lambda error: state["errors"].append(str(error)))

        def route(r):
            url = urlsplit(r.request.url)
            if url.netloc != "localhost":
                return r.abort()
            if r.request.resource_type == "document":
                return r.fulfill(path=DIST / "index.html")
            if not url.path.startswith("/api/"):
                asset = (DIST / url.path.lstrip("/")).resolve()
                return r.fulfill(path=asset) if asset.is_relative_to(DIST) and asset.is_file() else r.abort()
            if url.path.endswith("/stream") or url.path.endswith("/telemetry/screens"):
                return r.fulfill(status=204)
            if url.path.endswith("/me"):
                return r.fulfill(json=dict(user=user, children=kids))
            if url.path.endswith("/pickup-guardians"):
                return r.fulfill(json={"items": [dict(id="guardian-test", display_name="[TEST] 김봄", relation="엄마")]})
            if url.path.endswith("/parent/ask"):
                state["asked"].append(r.request.post_data_json["text"])
                state["asks"].append(r.request.post_data_json)
                return r.fulfill(json={"source": "ai", "look": state["look"], "risk_level": "normal", "send": state["kind"] and {
                    "type": state["kind"], "date": None, "care": state["care"]}})
            if url.path.endswith("/replies") and r.request.method == "POST":
                state["replies"].append((url.path.split("/")[-2], r.request.post_data_json["body"]))
                return r.fulfill(status=202, json={"request_id": "sent-test"})
            if url.path.endswith("/notes") or url.path.endswith("/daily-notes"):
                return r.fulfill(json={"items": state["notes"], "total": len(state["notes"])})
            if url.path == "/api/v1/requests" and r.request.method == "POST":
                state["writes"].append(r.request.post_data_json)
                return r.fulfill(status=202, json={"request": {"id": "sent-test", "status": "received"}})
            if url.path == "/api/v1/requests/sent-test":
                return r.fulfill(json={"request": dict(id="sent-test", type="pickup", status="received", title="[TEST] 하원",
                    status_label="접수됨", created_at="2026-12-29T00:00:00Z", next_action=None, missing_fields=[]) | state["detail"],
                    "messages": state["messages"], "timeline": [], "care": None})
            return r.fulfill(json={"items": [], "total": 0, "counts": {}})

        page.route("**/*", route)
        page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(user)}));"
                             "sessionStorage.setItem('yuchion.token', '[TEST] token');")
        yield page, state
        assert not state["errors"], state["errors"]
        browser.close()


def open_card(page, kind="pickup"):
    page.goto(f"http://localhost/parent/buddy?type={kind}&form=1")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    page.get_by_text("[TEST] 아이1 보호자님", exact=False).first.wait_for()
    return card


def say(page, text):
    page.get_by_label("유치온 친구에게 말하기").fill(text)
    chat_send(page).click()
    page.wait_for_function("text => document.querySelector('textarea')?.value === text", arg=text)
    return page.get_by_role("region", name="보내기 전에 확인")


def photo(page, name="pickup"):
    if folder := os.getenv("SMALL_CAPTURE"):
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        page.evaluate("document.activeElement?.blur()")
        page.screenshot(path=str(path / f"{name}-{page.viewport_size['width']}-{os.getenv('SMALL_PHASE', 'after')}.png"),
                        full_page=True)


def test_pickup_keeps_unsent_fields_and_prefers_new_server_values(scene):
    page, state = scene
    card = open_card(page)
    card.get_by_role("button", name="[TEST] 김봄 · 엄마", exact=True).click()
    card.get_by_label("관계", exact=True).fill("엄마")
    card.get_by_label("시간", exact=True).fill("23:50")
    card = say(page, "[TEST] 하원 부탁을 덧붙여요")
    assert state["asks"][-1]["open_card"] == {"type": "pickup", "care": {"pickup_name": "[TEST] 김봄",
                                                                       "pickup_relation": "엄마", "pickup_time": "23:50"}}
    photo(page)
    assert card.get_by_label("오는 분", exact=True).input_value() == "[TEST] 김봄"
    assert card.get_by_label("시간", exact=True).input_value() == "23:50"
    assert card.get_by_role("button", name="[TEST] 김봄 · 엄마", exact=True).get_attribute("aria-pressed") == "true"
    state["care"] = dict(pickup_time="23:55", pickup_relation="")
    card = say(page, "[TEST] 23:55로 부탁해요")
    assert card.get_by_label("시간", exact=True).input_value() == "23:55"
    assert card.get_by_label("관계", exact=True).input_value() == "엄마"
    state["care"] = dict(pickup_name="[TEST] 이가을")
    card = say(page, "[TEST] 이가을이 가요")
    assert card.get_by_label("오는 분", exact=True).input_value() == "[TEST] 이가을"
    assert card.get_by_role("button", name="[TEST] 김봄 · 엄마", exact=True).get_attribute("aria-pressed") == "false"
    assert card.get_by_label("관계", exact=True).input_value() == ""  # 앞사람의 관계는 새 사람에게 붙지 않는다
    state["care"] = dict(pickup_relation="할머니")
    card = say(page, "[TEST] 할머니가 가요")
    assert card.get_by_label("오는 분", exact=True).input_value() == "" and card.get_by_label("관계", exact=True).input_value() == "할머니"
    state["care"] = {}
    card.get_by_label("시간", exact=True).fill("23:50")
    card = say(page, "[TEST] 3시에서 4시 사이에 가요")
    assert card.get_by_label("시간", exact=True).input_value() == ""  # 다 못 읽은 시간은 앞 시간으로 채우지 않고 묻는다
    card.get_by_label("시간", exact=True).fill("23:55")
    state["care"] = dict(pickup_name="[TEST] 이가을")
    card = say(page, "[TEST] 이가을이 가요")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    send_button(card).click()
    card.wait_for(state="detached")
    assert state["writes"][0]["pickup_name"] == "[TEST] 이가을"
    assert state["writes"][0]["pickup_time"] == "23:55"
    assert "pickup_guardian_id" not in state["writes"][0] and not state["writes"][0].get("pickup_relation")


def test_kind_and_child_changes_never_inherit(scene):
    page, state = scene
    card = open_card(page)
    card.get_by_label("시간", exact=True).fill("23:50")
    state["kind"] = "medication"
    card = say(page, "[TEST] 약도 부탁해요")
    assert card.get_by_label("시간", exact=True).input_value() == ""
    card = open_card(page)
    card.get_by_label("오는 분", exact=True).fill("[TEST] 김봄")
    card.get_by_label("시간", exact=True).fill("23:50")
    page.get_by_role("button", name="[TEST] 아이2", exact=True).click()
    state["kind"] = "pickup"
    card = say(page, "[TEST] 둘째 하원 부탁해요")
    assert "[TEST] 아이2" in card.inner_text()
    assert card.get_by_label("오는 분", exact=True).input_value() == ""
    assert card.get_by_label("시간", exact=True).input_value() == ""


def test_sent_card_never_inherits(scene):
    page, state = scene
    card = open_card(page)
    card.get_by_label("오는 분", exact=True).fill("[TEST] 김봄")
    card.get_by_label("시간", exact=True).fill("23:50")
    send_button(card).click()
    card.wait_for(state="detached")
    assert len(state["writes"]) == 1
    page.get_by_role("button", name="다른 내용 새로 말하기", exact=True).click()
    card = say(page, "[TEST] 새 하원 부탁이에요")
    assert "open_card" not in state["asks"][-1]
    assert card.get_by_label("오는 분", exact=True).input_value() == ""
    assert card.get_by_label("시간", exact=True).input_value() == ""


def test_medication_keeps_other_fields_unless_name_changes(scene):
    page, state = scene
    for care, body, expected in [
        ({}, "[TEST] 부탁을 덧붙여요", ("[TEST] 시럽", "5ml", "점심 먹은 뒤")),
        ({"medication_name": "새약"}, "[TEST] 새약 부탁해요", ("새약", "", "")),
        ({"medication_dose": "2ml"}, "[TEST] 2ml 부탁해요", ("[TEST] 시럽", "2ml", "점심 먹은 뒤")),
        ({"medication_time": "간식 먹은 뒤"}, "[TEST] 간식 먹은 뒤 부탁해요", ("[TEST] 시럽", "5ml", "간식 먹은 뒤")),
    ]:
        card = open_card(page, "medication")
        for label, value in zip(("약", "양", "시간"), ("[TEST] 시럽", "5ml", "점심 먹은 뒤")):
            card.get_by_label(label, exact=True).fill(value)
        state.update(kind="medication", care=care)
        card = say(page, body)
        assert state["asks"][-1]["open_card"] == {"type": "medication", "care": {
            "medication_name": "[TEST] 시럽", "medication_dose": "5ml", "medication_time": "점심 먹은 뒤"}}
        assert tuple(card.get_by_label(label, exact=True).input_value() for label in ("약", "양", "시간")) == expected


def test_pickup_time_change_keeps_typed_person(scene):
    page, state = scene
    card = open_card(page)
    card.get_by_label("오는 분", exact=True).fill("김하늘")
    card.get_by_label("관계", exact=True).fill("이모")
    state["care"] = {}
    card = say(page, "4시 반으로 바꿔 주세요")
    assert state["asks"][-1]["open_card"] == {"type": "pickup", "care": {"pickup_name": "김하늘", "pickup_relation": "이모"}}
    assert [card.get_by_label(label, exact=True).input_value() for label in ("오는 분", "관계", "시간")] == [
        "김하늘", "이모", "16:30"]


def fix(page, body):
    """#937의 직접 편집: 열린 카드 안에서 글을 고쳐요. 보내기를 누를 때 날·돌봄 칸만 다시 읽어요."""
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.get_by_label("선생님께 보낼 말", exact=True).fill(body)
    assert card.get_by_label("선생님께 보낼 말", exact=True).input_value() == body
    return card


def test_fixing_a_note_reply_stays_a_note_reply(scene):
    page, state = scene
    state["notes"] = [dict(id="note-test", child_id="child-1", note_date="2026-12-29", status="sent", body="[TEST] 숲에서 놀았어요",
                           photos=[], created_at="2026-12-29T07:00:00Z", sent_at="2026-12-29T08:00:00Z")]
    state.update(kind=None, look=[dict(what="note", **{"from": "2026-12-29", "to": "2026-12-29"})])  # AI에게 물으면 알림장만 찾아 준다
    page.goto("http://localhost/parent/buddy?note=2026-12-29")
    page.get_by_role("button", name="선생님께 답장 쓸게요", exact=True).click()
    page.get_by_placeholder("내용을 적어 주세요").wait_for()
    card = say(page, "[TEST] 숲에서 즐거웠대요")
    assert not card.get_by_role("group", name="요청 종류").count()
    card = fix(page, "[TEST] 숲에서 즐거웠대요. 고맙습니다")
    assert not card.get_by_role("group", name="요청 종류").count()
    card = fix(page, "[TEST] 숲 이야기를 많이 했어요. 고맙습니다")  # 두 번 고쳐도 같다
    assert not card.get_by_role("group", name="요청 종류").count()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    send_button(card).click()
    card.wait_for(state="detached")
    assert state["replies"] == [("note-test", "[TEST] 숲 이야기를 많이 했어요. 고맙습니다")]
    assert not state["asked"] and not state["writes"]


def test_fixing_keeps_the_kind_a_guardian_picked(scene):
    page, state = scene
    # 카드의 종류 바꾸기는 없어졌어요. 직접 고른 상담을 편집해도 실제 상담으로 보내요.
    card = open_card(page, "consultation")
    card = fix(page, "[TEST] 요즘 친구와 자주 다퉈서 뵙고 싶어요")
    assert not state["asked"] and not card.get_by_role("group", name="요청 종류").count()
    card.get_by_role("button", name="보내기", exact=True).click()
    card.wait_for(state="detached")
    assert state["writes"][0]["type"] == "consultation"
    assert state["writes"][0]["body"] == "[TEST] 요즘 친구와 자주 다퉈서 뵙고 싶어요"
    # 새로 말한 다른 부탁은 AI가 고르고, 카드에서 고친 약은 전송 전에 다시 읽어요.
    page.get_by_role("button", name="다른 내용 새로 말하기").click()
    state.update(kind="medication", care=dict(medication_name="감기약"))
    card = say(page, "[TEST] 내일 감기약 먹여 주세요")
    assert card.get_by_label("약", exact=True).input_value() == "감기약"
    state["care"] = dict(medication_name="기침약")
    card = fix(page, "[TEST] 내일 기침약 먹여 주세요")
    card.get_by_role("button", name="보내기", exact=True).click()
    card.get_by_text("글을 다시 읽었어요. 칸을 확인하고 보내 주세요.").wait_for()
    assert card.get_by_label("약", exact=True).input_value() == "기침약" and len(state["asked"]) == 2
    card.get_by_role("button", name="보내기", exact=True).click()
    card.wait_for(state="detached")
    assert state["writes"][1]["type"] == "medication" and state["writes"][1]["medication_name"] == "기침약"


@pytest.mark.parametrize("answered", [False, True], ids=["notice-only", "after-an-answer"])
def test_a_confirmed_notice_ends_without_looking_answered(scene, answered):
    """답을 바라지 않고 알려 준 글은 선생님이 확인하면 끝나요. 받은 답이 없으면 '답변' 단계도 보이지 않아요."""
    page, state = scene
    state["detail"] = dict(type="inquiry", status="completed", status_label="선생님이 확인했어요", title="[TEST] 내일부터 새 물통을 보내요")
    state["messages"] = [dict(id=1, sender_type="user", sender_role="parent", body="[TEST] 내일부터 새 물통을 보내요.", created_at="2026-12-29T00:00:00Z")]
    if answered:
        state["messages"].append(dict(id=2, sender_type="user", sender_role="teacher", body="[TEST] 네, 알겠습니다.", created_at="2026-12-29T01:00:00Z"))
    page.goto("http://localhost/parent/requests/sent-test")
    steps = page.get_by_role("list", name="진행 단계")
    steps.wait_for()
    names = [name.split("\n")[0] for name in steps.get_by_role("listitem").all_inner_texts()]
    assert names == (["접수", "선생님 확인", "답변", "완료"] if answered else ["접수", "선생님 확인", "완료"])
    assert page.get_by_text("선생님이 확인했어요", exact=True).first.is_visible()
    said = page.get_by_role("main").inner_text() if page.get_by_role("main").count() else page.locator("body").inner_text()
    assert ("선생님이 글을 확인했어요." in said) is not answered and "답변 도착" not in said and "확인하고 있어요" not in said
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    photo(page, "confirmed-notice" if not answered else "confirmed-after-answer")
