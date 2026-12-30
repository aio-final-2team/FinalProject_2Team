"""[TEST] 앞사람이 남긴 것이 다음 사람 화면에 나오지 않고, 못 불러온 설정을 지우지 않아요."""
import json
import re

import pytest

from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_m732_screens import live as live
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


def running(client, actor):
    response = client.post(f"{BASE}/bus/routes/{seed.BUS_ROUTE}/runs", headers=actor, json={"direction": "inbound"})
    assert response.status_code == 201, response.text
    return response.json()


def test_another_teachers_bus_run_is_not_taken_over(live, client, teacher_other):
    """앞 선생님의 운행이 폰에 남아 있어도 내 운행처럼 이어 받거나 위치를 보내지 않아요."""
    page, open_page, writes = live
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 37.49, "longitude": 127.06})
    run = running(client, teacher_other)
    page.add_init_script(f"localStorage.setItem('v2-bus-run', JSON.stringify({json.dumps(run | {'route_name': '[TEST] 노선'})}))")
    open_page("teacher", "/teacher/bus")
    page.get_by_text(re.compile("등원 운행 중 · ")).wait_for()
    writes.clear()
    page.context.set_geolocation({"latitude": 37.50, "longitude": 127.06})
    page.wait_for_timeout(1500)
    assert not page.get_by_role("button", name="운행 끝내기").count() and not page.get_by_text("운행을 마쳤어요").count()
    assert not [w for w in writes if w[1].endswith("/positions")]
    assert page.evaluate("localStorage.getItem('v2-bus-run')") is None


def test_signing_out_forgets_the_run_and_the_same_teacher_gets_it_back(live, client, teacher):
    page, open_page, _ = live
    run = running(client, teacher)
    open_page("teacher", "/teacher/bus")
    page.get_by_role("button", name="운행 끝내기").wait_for()
    assert page.evaluate("JSON.parse(localStorage.getItem('v2-bus-run')).id") == run["id"]
    page.goto("http://localhost/teacher/all")
    page.get_by_role("button", name="로그아웃").click()
    page.wait_for_url("**/login")
    assert page.evaluate("localStorage.getItem('v2-bus-run')") is None
    assert store.state().bus_runs[next(iter(store.state().bus_runs))]["status"] == "running"
    open_page("teacher", "/teacher/bus")
    page.get_by_role("button", name="운행 끝내기").wait_for()


def test_quiet_time_is_not_erased_before_it_loads(live, client, teacher):
    page, open_page, writes = live
    path = f"{BASE}/me/notification-settings"
    assert client.patch(path, headers=teacher, json={"quiet_start": "19:00", "quiet_end": "07:30"}).status_code == 200
    down = lambda r: r.fulfill(status=503, json={"error": {"code": "UPSTREAM_UNAVAILABLE", "message": "[TEST]"}})
    held = []
    page.route("**" + path, lambda r: down(r) if held else held.append(r))
    open_page("teacher", "/teacher/notify-settings")
    save = page.get_by_role("button", name="저장", exact=True)
    save.wait_for()
    assert save.is_disabled()  # 아직 불러오는 중
    down(held[0])
    page.get_by_text("정해 둔 시간을 불러오지 못했어요").wait_for()
    assert not save.count()
    page.unroute("**" + path)
    page.get_by_role("button", name="다시 불러오기").click()
    page.wait_for_function("document.querySelector('input[type=time]')?.value === '19:00'")
    assert save.is_enabled()
    save.click()
    page.get_by_text("저장했어요").wait_for()
    assert [w[2] for w in writes if w[1] == path] == [{"quiet_start": "19:00", "quiet_end": "07:30"}]


def test_teacher_without_a_class_is_told_when_they_can_upload(live, client):
    page, open_page, _ = live
    page.route("**/api/v1/documents?*", lambda r: r.fulfill(json={"items": [], "total": 0, "page": 1, "size": 100}))
    open_page("teacher", "/teacher/notices")
    page.add_init_script("const u = JSON.parse(sessionStorage.getItem('yuchion.user')); u.classroom_ids = []; u.classrooms = []; sessionStorage.setItem('yuchion.user', JSON.stringify(u));")
    # /me의 최신 소속으로 세션을 동기화하므로 서버 대역도 담당 반이 없는 상태로 준다.
    from app.mock import store
    teacher_user=next(u for u in store.state().users.values() if u.login_id=="teacher01")
    page.route("**/api/v1/me", lambda r: r.fulfill(json={"user": {"id":str(teacher_user.id),"role":"teacher","display_name":teacher_user.display_name,"org_id":str(teacher_user.org_id),"classroom_ids":[],"classrooms":[],"consents_complete":True},"children":[]}))
    page.reload()
    page.get_by_role("button", name="자료 올리기").click()
    sheet = page.get_by_role("dialog", name="자료 올리기")
    sheet.get_by_text("담당 반이 정해지면 우리 반 자료를 올릴 수 있어요. 원 전체 자료는 원장님이 올려요.").wait_for()
    assert not sheet.get_by_text("원 전체 자료로 올라가요").count() and not sheet.locator("input[type=file]").count()


@pytest.mark.parametrize("role", ["teacher", "director"])
def test_same_file_again_says_what_is_really_shared(live, client, role, teacher, director):
    """같은 파일을 교직원만으로 다시 올려도 앞의 범위 그대로예요. 올렸다고 하지 않고 지금 범위와 바꾸는 길을 보여요."""
    page, open_page, _ = live
    data = {"doc_type": "notice", "visibility": "all", "effective_from": "2026-12-30", "display_title": "겨울 안내"}
    if role == "teacher":
        data["classroom_ids[]"] = str(seed.CLASS_STAR)
    made = client.post(f"{BASE}/documents", headers=teacher if role == "teacher" else director, data=data,
                       files={"file": ("a.txt", "[TEST] 겨울 안내".encode(), "text/plain")}).json()["document"]
    # 파일이 든 요청은 화면 도구가 그대로 넘기지 못해서, 서버의 '이미 있어요' 응답을 그대로 줘요.
    page.route("**/api/v1/documents", lambda r: r.fulfill(status=200, json={"document": made}) if r.request.method == "POST" else r.fallback())
    open_page(role, f"/{role}/notices")
    page.get_by_role("button", name="자료 올리기").click()
    sheet = page.get_by_role("dialog", name="자료 올리기")
    sheet.locator("input[type=file]").set_input_files({"name": "a.txt", "mimeType": "text/plain", "buffer": "[TEST] 겨울 안내".encode()})
    sheet.get_by_role("radio", name="교직원만").click()
    sheet.locator("input[type=date]").fill("2027-01-04")
    sheet.get_by_role("button", name="올리기", exact=True).click()
    sheet.get_by_text("같은 파일이 이미 있어서 새로 올리지 않았어요").wait_for()
    text = sheet.inner_text()
    assert "‘겨울 안내’ 자료로 올라가 있어요" in text and "모두 볼 수 있어요" in text and "올렸어요" not in text
    sheet.get_by_role("link", name="올려 둔 자료 보기").click()
    page.wait_for_url(f"**/{role}/class/{made['id']}")
    page.get_by_role("button", name="자료 내리기").wait_for()
