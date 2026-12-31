"""[TEST] 휴대폰 폭 사진 화면: '아이가 있나요?'에 답하면 다시 열어도 남고, '있어요'면 아이를 골라 그 집에 보낼 수 있다."""

import re
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core import class_photos as rules, jobs, media
from app.mock import seed
from tests.integration.api.test_m732_screens import live as live, private
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_class_photos import PHOTO, encoded_photo

ROOT = f"/api/v1/classrooms/{seed.CLASS_STAR}/class-photos"


def test_answers_stay_and_picked_child_can_be_sent(live, client, teacher, monkeypatch, tmp_path):
    page, open_page, writes = live
    page.set_viewport_size({"width": 390, "height": 844})
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    files = [("files", ("[TEST]a.jpg", PHOTO, "image/jpeg")), ("files", ("[TEST]b.png", encoded_photo("PNG"), "image/png"))]
    made = client.post(ROOT, params={"taken_on": today}, headers=teacher, files=files)
    assert made.status_code == 201
    consents = client.get(f"/api/v1/classrooms/{seed.CLASS_STAR}/consents", headers=teacher).json()["items"]
    waiting = next(c["display_name"] for c in consents if not c["complete"])  # 보호자가 얼굴 찾기에 아직 동의하지 않은 아이
    try:
        check(page, open_page, writes, client, waiting)
    finally:  # 오늘 날짜 사진이라 같은 DB를 쓰는 다음 화면 시험에 섞이지 않게 지운다
        for photo in made.json()["items"]:
            client.delete(f"/api/v1/class-photos/{photo['id']}", headers=teacher)


def check(page, open_page, writes, client, waiting):
    open_page("teacher", "/teacher/photos")
    ask = page.get_by_label("얼굴을 찾지 못한 사진")
    ask.get_by_role("button", name="없어요").first.click()
    ask.get_by_role("button", name="있어요").click()
    sheet = page.get_by_role("dialog", name="사진 속 아이 고르기")
    sheet.get_by_text("흐린 아이는 보호자가 아직 얼굴 찾기에 동의하지 않아 고를 수 없어요.").wait_for()
    assert sheet.get_by_role("button", name=waiting, exact=True).is_disabled()  # 동의 전 아이는 흐리게, 누를 수 없음(#767)
    assert sheet.get_by_role("button", name="하늘").is_enabled()
    sheet.get_by_role("button", name="하늘").click()
    sheet.get_by_role("button", name="1명 저장").click()
    sheet.wait_for(state="detached")
    assert [w[0] for w in writes if "/class-photos/" in w[1]] == ["PUT", "PUT"]

    page.reload()  # 화면을 나갔다 와도 서버가 답을 돌려준다
    ask = page.get_by_label("얼굴을 찾지 못한 사진")
    ask.get_by_role("button", name=re.compile("아이 없음.*되돌리기")).wait_for()
    ask.get_by_role("button", name=re.compile("하늘.*되돌리기")).wait_for()
    assert not ask.get_by_role("button", name="있어요").count()
    page.get_by_role("button", name="가정에 보낼 사진 고르기 · 1장").click()
    page.get_by_role("dialog", name="가정에 보내기").get_by_role("button", name="다음 · 1장").click()
    page.get_by_role("button", name="1장 · 1가정에 보내기").click()
    page.get_by_text("1장을 1가정 앨범에 보냈어요", exact=True).wait_for()
    parent = client.post("/api/v1/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()
    mine = client.get("/api/v1/class-photos", headers={"Authorization": f"Bearer {parent['access_token']}"}).json()
    tagged = next(w[1].split("/")[-2] for w in writes if w[1].endswith("/children"))
    assert tagged in [p["id"] for p in mine["items"]]
    private(page)


def test_face_check_shows_the_face_large_and_whole_photo_on_tap(live):
    """얼굴 확인에서 그 얼굴 둘레를 크게 보여 주고, 누르면 사진 전체를 연다."""
    from io import BytesIO
    from uuid import uuid4

    from PIL import Image

    page, open_page, _ = live
    page.set_viewport_size({"width": 390, "height": 844})
    out = BytesIO()
    Image.new("RGB", (2000, 1500), "white").save(out, "JPEG")
    pid, fid = str(uuid4()), str(uuid4())
    face = dict(id=fid, box=[900, 600, 960, 680], det=0.9, decision="ambiguous", child_id=None, decided_by=None,
                candidates=[dict(child_id=str(seed.CHILD), percent=32)])
    day = dict(items=[dict(id=pid, status="ready", file_url=f"/api/v1/files/{pid}", faces=[face])], children=[],
               blurry=[], review=[dict(face, photo_id=pid)], unclassified=[], no_children=[])
    page.route(re.compile(r"/api/v1/classrooms/[^/]+/class-photos\?"), lambda r: r.fulfill(json=day))
    page.route(re.compile(r"/api/v1/files/"), lambda r: r.fulfill(body=out.getvalue(), content_type="image/jpeg"))
    open_page("teacher", "/teacher/photos/faces")
    large = page.get_by_role("button", name=re.compile("사진 전체 보기"))
    large.wait_for()
    shown = page.get_by_alt_text("확인할 얼굴").bounding_box()
    assert shown["width"] > 2000 * 250 / (80 * 2.2) * 0.9  # 얼굴(80픽셀)이 화면에서 100픽셀 넘게 커졌다
    body = page.locator("body").inner_text()
    assert "등록된 얼굴" not in body and "짐작 32%" in body  # 보호자 등록이 0명이어도 맞는 말만
    large.click()
    viewer = page.get_by_role("dialog", name="사진 크게 보기")
    viewer.wait_for()
    # 두 손가락으로 벌리면 사진이 커지고, 얼굴 상자는 사진 속 같은 자리에 남는다
    viewer.locator("img").wait_for()
    page.wait_for_timeout(500)
    photo, mark = viewer.locator("img"), viewer.locator("img ~ *").first

    def spot():
        p, f = photo.bounding_box(), mark.bounding_box()
        return p["width"], (f["x"] + f["width"] / 2 - p["x"]) / p["width"], (f["y"] + f["height"] / 2 - p["y"]) / p["height"]

    before, r = spot(), photo.bounding_box()
    x, y, hand = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2, page.context.new_cdp_session(page)
    for kind, gap in [("touchStart", 30), *(("touchMove", 30 + 6 * k) for k in range(1, 9))]:
        hand.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x - gap, "y": y, "id": 0}, {"x": x + gap, "y": y, "id": 1}]})
    hand.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_timeout(500)
    after = spot()
    assert after[0] > before[0] * 2 and max(abs(after[1] - before[1]), abs(after[2] - before[2])) < 0.01, (before, after)
    private(page)


def test_face_status_says_what_unregistered_children_are_found_with(live):
    """얼굴 등록 현황이 사진 화면과 같은 사실을 말한다: 등록 전이어도 동의한 아이는 원 사진·선생님 확인 얼굴로 찾는다."""
    page, open_page, _ = live
    page.set_viewport_size({"width": 390, "height": 844})
    open_page("teacher", "/teacher/class-faces")
    page.get_by_text("원에 있는 아이 사진과 선생님이 확인한 얼굴로", exact=False).wait_for()
    private(page)


def test_growth_video_made_before_is_there_after_leaving(live):
    """[TEST] 성장 영상 탭을 새로 열어도(창을 닫았다 열기) 이미 만든 영상을 다시 볼 수 있다."""
    page, open_page, writes = live
    page.set_viewport_size({"width": 390, "height": 844})
    video = dict(id="00000000-0000-4000-8000-00000000e001", child_id=str(seed.CHILD), status="done",
                 created_at="2026-12-24T03:00:00Z", size_bytes=1000, error=None,
                 file_url="/api/v1/growth-videos/00000000-0000-4000-8000-00000000e001/file")
    page.route(re.compile(r"/api/v1/children/[^/]+/growth-videos$"),
               lambda r: r.fulfill(json={"items": [video]}) if r.request.method == "GET" else r.fallback())
    page.route(re.compile(r"/api/v1/growth-videos/[^/]+$"), lambda r: r.fulfill(json=video))
    open_page("parent", "/parent/child")
    page.get_by_role("tab", name="성장 영상").click()
    page.get_by_role("button", name="영상 보기").wait_for()
    assert not page.get_by_role("button", name="성장 영상 만들기").count()
    assert not any(w[1].endswith("/growth-videos") for w in writes)
    private(page)


def test_album_offers_face_enrollment_only_until_it_is_done(live):
    """[TEST] 앨범의 얼굴 등록 줄은 아직 등록 안 한 집에만, 등록한 집은 전체 메뉴에서 다시 등록·지우기."""
    page, open_page, _ = live
    page.set_viewport_size({"width": 390, "height": 844})
    state = {"status": "none", "used": 0, "total": 0, "updated_at": None}
    page.route(re.compile(r"/api/v1/children/[^/]+/face-enrollment$"), lambda r: r.fulfill(json=state))
    open_page("parent", "/parent/child")
    page.get_by_role("link", name=re.compile("아이 얼굴 등록")).wait_for()
    state.update(status="ready", used=30, total=30, updated_at="2026-12-24T03:00:00Z")
    page.reload()
    page.get_by_role("heading").first.wait_for()
    page.wait_for_load_state("networkidle")
    assert not page.get_by_role("link", name=re.compile("아이 얼굴 등록")).count()
    page.goto("http://localhost/parent/all")
    page.get_by_role("link", name=re.compile("아이 얼굴 등록")).wait_for()
    private(page)


def test_agreeing_again_goes_to_face_enrollment_only_for_a_child_not_enrolled(live):
    """[TEST] 약관이 바뀌어 다시 동의할 때 모두 등록했으면 원래 가던 곳으로, 형제 중 등록 안 한 아이가 있으면 그 아이로(성주 #767)."""
    from app.mock import store

    page, open_page, _ = live
    page.set_viewport_size({"width": 390, "height": 844})
    store.state().children[seed.CHILD_OTHER].guardian_ids.append(seed.PARENT)  # 형제
    status = {str(seed.CHILD): "ready", str(seed.CHILD_OTHER): "ready"}
    page.route(re.compile(r"/api/v1/children/[^/]+/face-enrollment$"), lambda r: r.fulfill(json={
        "status": status[r.request.url.split("/")[-2]], "used": 0, "total": 0, "updated_at": None}))
    asked = {"terms_version": "[TEST] 새 판", "complete": False,
             "items": [{"item": "child_face", "label": "아이 얼굴 찾기", "required": True, "agreed_at": None}]}
    page.route(re.compile(r"/api/v1/consents$"), lambda r: r.fulfill(json=asked if r.request.method == "GET" else {
        **asked, "complete": True, "items": [{**asked["items"][0], "agreed_at": "2026-12-24T14:00:00Z"}]}))
    for sibling, lands in (("ready", "**/parent/home"), ("none", f"**/parent/children/{seed.CHILD_OTHER}/face-enrollment")):
        status[str(seed.CHILD_OTHER)] = sibling
        open_page("parent", "/consents/agree")
        page.get_by_role("button", name="모두 동의합니다").click()
        for box in page.get_by_role("button", name=re.compile("직접 선택")).all():
            box.click()
        page.get_by_role("button", name="동의하고 시작하기").click()
        page.wait_for_url(lands)
