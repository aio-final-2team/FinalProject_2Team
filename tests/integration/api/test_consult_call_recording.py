"""[TEST] 화상 상담 중 [녹음 시작]이 화상 방 안에서 실제로 녹음하고, 나가면 파일 고르기 없이 올라가는지 본다.
화상 방은 가짜 Jitsi 화면(방 안 소리 두 개)에 실제 infra/jitsi/custom-config.js를 넣어 쓴다. 서버 응답은 시험이 정해 준다."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app import backend
from app.mock import store
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_qa24_talk_screens import MEDIA_OK

ROOT = Path(__file__).resolve().parents[3]
MEET = "https://meet.test"
# 가짜 Jitsi: 담임 마이크 440Hz와 보호자 1500Hz가 방 안 소리로 있다
ROOM_PAGE = """<!doctype html><body><script>
var config = {}, blockPause = false;
window.addEventListener("message", function (e) { if (blockPause && e.data && e.data.cmd === "pause") e.stopImmediatePropagation(); });
var ac = new AudioContext();
function tone(f) { var o = ac.createOscillator(), d = ac.createMediaStreamDestination(); o.frequency.value = f; o.connect(d); o.start(); return d.stream; }
var mine = tone(440), theirs = tone(1500);
window.APP = { store: { getState: function () { return { "features/base/tracks": [
  { local: true, mediaType: "audio", jitsiTrack: { getOriginalStream: function () { return mine; } } },
  { local: false, mediaType: "audio", jitsiTrack: { getOriginalStream: function () { return theirs; } } }] }; },
  subscribe: function () { return function () {}; } } };
</script>{script}</body>"""


@pytest.fixture
def call(web, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    page.set_viewport_size({"width": 390, "height": 844})
    at = lambda m: (datetime.now(timezone.utc) + timedelta(minutes=m)).isoformat()  # noqa: E731
    rid, bid = str(uuid4()), str(uuid4())
    detail = dict(request=dict(id=rid, title="[TEST] 상담", type="consultation", status="sent_or_booked", status_label="확정"),
                  consultation=dict(booking=dict(id=bid, room=None, mode="video", period=dict(start=at(-5), end=at(25)),
                                                 expected_end_at=None, recording_started_at=None)), messages=[], timeline=[])
    seen = dict(status=[], uploads=[], note=None, closed=None, offline=False)

    def setup(*, script=True, consent=True, refuse=False):
        tag = f"<script>{(ROOT/'infra/jitsi/custom-config.js').read_text()}</script>" if script else ""
        page.route(f"{MEET}/**", lambda r: r.fulfill(content_type="text/html", body=ROOM_PAGE.replace("{script}", tag)))
        page.route(re.compile(rf"/api/v1/requests/{rid}$"), lambda r: r.fulfill(json=detail))
        page.route(f"**/consultations/{bid}/join", lambda r: r.fulfill(json=dict(
            room_url=f"{MEET}/room", provider="jitsi", opens_at=at(-15), closes_at=at(55))))

        def status(r):
            on = r.request.post_data_json["recording"]
            seen["status"].append(on)
            if on and seen["closed"]:
                return r.fulfill(status=409, json=dict(error=dict(code="INVALID_TRANSITION", details=dict(problem=seen["closed"]))))
            if on and not consent:
                return r.fulfill(status=422, json=dict(error=dict(code="VALIDATION_FAILED", message="[TEST] 동의 없음")))
            r.fulfill(json=dict(recording_started_at=at(0) if on else None))
        page.route(f"**/consultations/{bid}/recording-status", status)
        note = dict(id=str(uuid4()), booking_id=bid, status="pending", content=None, ai_original=None, failure_reason=None,
                    created_at=at(0), updated_at=at(0), confirmed_at=None)

        def upload(r):
            if seen["offline"]:
                return r.abort()
            if refuse:
                return r.fulfill(status=422, json=dict(error=dict(code="VALIDATION_FAILED", details=dict(
                    field="child_id", problem="보호자가 동의를 거뒀어요."))))
            seen["uploads"].append(r.request.post_data_buffer)
            seen["note"] = note
            r.fulfill(status=202, json=note)
        page.route(f"**/consultations/{bid}/recordings", upload)
        page.route(f"**/consultations/{bid}/note", lambda r: r.fulfill(json=seen["note"]) if seen["note"]
                   else r.fulfill(status=404, json=dict(error=dict(code="NOT_FOUND"))))
        page.add_init_script(f"({MEDIA_OK})()")  # 화면은 마이크를 먼저 묻고 방을 연다. 시험 브라우저엔 마이크가 없다
        open_page("teacher", f"/teacher/consults/{rid}")
        page.get_by_role("button", name="화상 들어가기").click()
        page.locator("iframe[title='화상 상담']").wait_for()
        return page

    return setup, seen


CONTENT = dict(summary="[TEST] 앞부분 요약", parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None)


def draft(seen):
    front = seen["note"] or dict(id=str(uuid4()), booking_id=str(uuid4()), failure_reason=None, confirmed_at=None,
                                 created_at=datetime.now(timezone.utc).isoformat())
    seen["note"] = {**front, "status": "draft", "content": CONTENT, "ai_original": dict(transcript="[TEST] 앞 대본", content=CONTENT)}


def record_and_leave(page):
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="나가기").click()
    page.get_by_role("dialog").get_by_role("button", name="나가기").click()


def test_reopened_call_records_the_rest_after_front_is_ready(call):
    """창이 닫혀 앞부분이 이미 올라간 상담에도 다시 들어가 녹음하고, 앞부분 초안이 나오면 뒷부분이 올라간다."""
    setup, seen = call
    draft(seen)
    seen["note"].update(status="processing", content=None, ai_original=None)
    page = setup()
    record_and_leave(page)
    page.get_by_text("앞 녹음 정리가 끝나면 올려서 한 기록으로 이어요", exact=False).wait_for()
    assert seen["uploads"] == []
    page.screenshot(path=str(ROOT / "var" / "shots" / "consult_more_waiting_390.png"), full_page=True)
    with page.expect_request(re.compile(r"/recordings$"), timeout=15_000):
        draft(seen)
    page.get_by_text("초안 만드는 중", exact=False).wait_for()
    assert len(seen["uploads"]) == 1
    draft(seen)
    seen["note"].update(failure_reason="[TEST] 내부 사유", failure_message="[TEST] 뒷부분을 정리하지 못했어요.")
    page.get_by_text("[TEST] 뒷부분을 정리하지 못했어요.").wait_for(timeout=15_000)
    assert page.get_by_label("요약").first.input_value() == CONTENT["summary"]


def test_front_left_on_device_goes_up_before_recording_again(call):
    """앞부분이 아직 기기에 남아 있으면 [녹음 시작]이 그것부터 올려서 앞뒤 녹음이 한 파일에 섞이지 않는다."""
    setup, seen = call
    page = setup()
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    page.wait_for_timeout(5000)  # 조각은 4초마다 기기에 쌓인다
    seen["offline"] = True
    page.reload()
    page.get_by_text("녹음을 아직 올리지 못했어요").wait_for()
    page.get_by_role("button", name="화상 들어가기").click()
    page.locator("iframe[title='화상 상담']").wait_for()
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_role("alert").get_by_text("앞서 녹음한 것을 먼저 올려야 해요", exact=False).wait_for()
    seen["offline"] = False
    record_and_leave(page)
    assert len(seen["uploads"]) == 1
    page.get_by_text("앞 녹음 정리가 끝나면", exact=False).wait_for()
    with page.expect_request(re.compile(r"/recordings$"), timeout=15_000):
        draft(seen)
    page.get_by_text("초안 만드는 중", exact=False).wait_for()
    assert [body.count(b"\x1a\x45\xdf\xa3") for body in seen["uploads"]] == [1, 1]


def test_server_reason_is_shown_when_note_cannot_continue(call):
    setup, seen = call
    seen["closed"] = "[TEST] 선생님이 고친 기록이 있어요."
    draft(seen)
    page = setup()
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_role("alert").get_by_text(seen["closed"]).wait_for()
    assert not page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").count() and seen["uploads"] == []


def test_record_pause_resume_and_leave_uploads_one_file(call):
    setup, seen = call
    page = setup()
    page.get_by_role("button", name="녹음 시작").click()  # 화상 화면이 다 열리기 전에 눌러도 기다렸다 켠다
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    shots = ROOT / "var" / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shots / "consult_call_recording_on_390.png"))
    page.wait_for_timeout(2500)
    page.get_by_role("button", name="녹음 멈춤").click()
    page.get_by_role("button", name="이어서 녹음").wait_for()
    assert not page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").count()
    page.get_by_role("button", name="이어서 녹음").click()
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="나가기").click()
    page.get_by_role("dialog").get_by_text("녹음은 나가면 바로 올라가요", exact=False).wait_for()
    with page.expect_request(re.compile(r"/recordings$")):
        page.get_by_role("dialog").get_by_role("button", name="나가기").click()
    page.get_by_text("초안 만드는 중", exact=False).wait_for()
    assert seen["status"][:3] == [True, False, True] and seen["status"][-1] is False
    body = seen["uploads"][0]
    assert len(seen["uploads"]) == 1 and b'filename="consult.webm"' in body and b"\x1a\x45\xdf\xa3" in body and len(body) > 1000
    assert not page.locator("input[type=file]").count()  # 파일을 고르지 않는다
    page.screenshot(path=str(ROOT / "var" / "shots" / "consult_call_recording_390.png"), full_page=True)


def test_room_without_recorder_says_why_and_never_shows_recording(call):
    setup, seen = call
    page = setup(script=False)
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_role("alert").get_by_text("이 화상 방에서는 아직 녹음할 수 없어요", exact=False).wait_for()
    assert not page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").count() and seen["status"] == []


def test_without_guardian_consent_nothing_is_recorded(call):
    setup, seen = call
    page = setup(consent=False)
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_role("alert").get_by_text("보호자의 AI 기록 동의가 없어", exact=False).wait_for()
    assert not page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").count()
    page.get_by_role("button", name="나가기").click()
    page.get_by_role("dialog").get_by_role("button", name="나가기").click()
    page.get_by_text("다시 들어갈 수 있어요", exact=False).first.wait_for()
    assert seen["uploads"] == []


def test_failed_pause_keeps_recording_sign(call):
    setup, seen = call
    page = setup()
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    room = next(f for f in page.frames if f.url.startswith(MEET))
    room.evaluate("() => { blockPause = true; }")
    page.get_by_role("button", name="녹음 멈춤").click()
    page.get_by_role("alert").get_by_text("녹음을 멈추지 못했어요", exact=False).wait_for()
    assert page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").count() and seen["status"] == [True]
    room.evaluate("() => { blockPause = false; }")
    page.get_by_role("button", name="녹음 멈춤").click()
    page.get_by_role("button", name="이어서 녹음").wait_for()
    assert seen["status"] == [True, False]


def test_refused_recording_can_be_deleted_from_device(call):
    setup, seen = call
    page = setup(refuse=True)
    page.get_by_role("button", name="녹음 시작").click()
    page.get_by_text("녹음 중 · 보호자 화면에도 표시돼요").wait_for()
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="나가기").click()
    page.get_by_role("dialog").get_by_role("button", name="나가기").click()
    page.get_by_text("보호자가 동의를 거뒀어요.", exact=False).wait_for()
    page.get_by_role("button", name="이 기기에서 지우기").click()
    page.get_by_role("button", name="정말 지우기").click()
    page.get_by_text("녹음을 아직 올리지 못했어요").wait_for(state="detached")
    left = """() => new Promise((ok) => { const r = indexedDB.open('yc-call-rec', 1);
        r.onsuccess = () => { const q = r.result.transaction('chunks').objectStore('chunks').count(); q.onsuccess = () => ok(q.result); }; })"""
    page.wait_for_function(f"async () => (await ({left})()) === 0")
    assert seen["uploads"] == []
