"""[TEST] 하원·투약을 확인하는 담임 화면을 휴대폰과 넓은 화면에서 눌러 봐요."""

import json
import re
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.mock import seed
from app.modules.requests import pickup_notice
from tests.integration.api.helpers import BASE
from tests.integration.api.test_parent_tour import browser as browser, tour as tour


def shot(page, name):
    folder = Path("var/test-artifacts/care-check")
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}_{page.viewport_size['width']}.png"))


@pytest.fixture
def desk(tour, client, parent):
    page, seen = tour
    page.set_default_timeout(5000)
    session = client.post(f"{BASE}/auth/login", json={"login_id": "teacher01", "password": seed.DEMO_PASSWORD}).json()
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(session['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {json.dumps(session['access_token'])});")

    def ask(kind, body, **fields):
        res = client.post(BASE + "/requests", headers=parent, json=dict(
            client_request_id=str(uuid4()), type=kind, child_id=str(seed.CHILD), body=f"[TEST] {body}", **fields))
        assert res.status_code == 202, res.text
        return res.json()["request"]["id"]

    def open_row(body):
        page.goto("http://localhost/teacher/care")
        page.locator(".care-page").get_by_role("button", name=re.compile(body)).first.click()
        sheet = page.get_by_role("dialog")
        sheet.wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        return sheet

    yield page, ask, open_row
    assert not seen["console"] and not seen["http"], seen


def test_teacher_checks_an_unregistered_person_twice(desk):
    page, ask, open_row = desk
    ask("pickup", "오늘은 옆집 이모가 데리러 가요", pickup_name="김이모", pickup_relation="옆집 이모", pickup_time="16:40")
    sheet = open_row("16:40|김이모|이모")
    go = sheet.get_by_role("button", name="확인했어요", exact=True)
    assert go.is_disabled()
    shot(page, "unreg_1_before")
    sheet.get_by_role("radio", name="보호자에게 전화로 확인했어요").click()
    shot(page, "unreg_2_picked")
    go.click()
    sheet.wait_for(state="detached")
    page.get_by_text("등록 안 된 분 · 보호자 전화 확인").wait_for()
    shot(page, "unreg_3_list")
    sheet = open_row("16:40|김이모|이모")
    assert sheet.get_by_role("button", name="인계했어요").is_disabled()
    sheet.get_by_role("radio", name="오신 분의 신분을 확인했어요").click()
    shot(page, "unreg_4_handover")
    sheet.get_by_role("button", name="인계했어요").click()
    sheet.wait_for(state="detached")
    shot(page, "unreg_5_done")


def test_teacher_sees_the_bus_stop_for_a_bus_pickup(desk):
    page, ask, open_row = desk
    ask("pickup", "오늘은 통학버스로 보내 주세요", pickup_method="bus", pickup_time="16:10")
    sheet = open_row("16:10|버스")
    shot(page, "bus_1")
    assert "통학버스" in sheet.inner_text() and "배정 정류장" in sheet.inner_text()
    assert not sheet.get_by_text("오는 분", exact=True).count()


def test_teacher_sees_that_the_message_names_someone_else(desk):
    page, ask, open_row = desk
    rid = ask("pickup", "오늘은 고모가 데리러 가요", pickup_guardian_id=str(seed.PARENT), pickup_time="16:20")

    class Model:
        def json(self, system, user):
            return {"differs": True, "person": "고모"}

    pickup_notice.read(UUID(rid), Model(), mode="mock")
    sheet = open_row("16:20|고모")
    shot(page, "notice_1")
    assert "글에는 “고모”, 고른 분은" in sheet.locator(".ai").first.inner_text()


def test_teacher_writes_when_the_medicine_was_given(desk):
    page, ask, open_row = desk
    ask("medication", "점심 뒤 시럽 2mL 먹여 주세요", medication_name="기침 시럽", medication_dose="2mL", medication_time="점심 뒤")
    open_row("기침 시럽|시럽").get_by_role("button", name="확인했어요", exact=True).click()
    page.get_by_role("dialog").wait_for(state="detached")
    sheet = open_row("기침 시럽|시럽")
    sheet.get_by_role("button", name="+ 실제 먹인 시각 적기").click()
    sheet.get_by_label("실제 먹인 시각", exact=True).last.fill("00:05")
    sheet.get_by_label("알림장에 남길 한 줄").fill("[TEST] 물과 함께 잘 먹었어요")
    shot(page, "med_1")
    sheet.get_by_role("button", name="투약 완료 기록").click()
    sheet.wait_for(state="detached")
    page.get_by_text("마친 일").click()
    page.get_by_text("00:05 투약 완료").wait_for()
    shot(page, "med_2")
