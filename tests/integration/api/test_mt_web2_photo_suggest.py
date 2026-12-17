"""[TEST] 사진 활동 제안이 막히거나 실패했을 때 직접 입력과 재시도 경로를 확인한다."""

from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.test_daily_notes import note_backend as note_backend
from tests.integration.api.test_mt_web_note_checks import MEMO, notebook as notebook
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_note_activities import (
    note_photo_env as note_photo_env, suggest_env as suggest_env, suggestion_events,
)


def test_virtual_only_guides_teacher_to_manual_entry(notebook, note_photo_env):
    page, _, writes, _ = notebook
    if note_photo_env == "mock":
        store.state().organizations[seed.ORG]["is_virtual"] = False
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE organizations SET is_virtual=false WHERE id=:id"), {"id": seed.ORG})
    page.get_by_role("button", name="사진 속 활동 찾기").click()
    page.get_by_text("실제 원 사진은 아직 AI로 보내지 않아요. 활동 글을 직접 적어 주세요.").wait_for()
    assert page.get_by_text("포토 에이전트", exact=True).is_visible()
    assert not page.get_by_role("button", name="다시 찾기").count()
    assert not page.get_by_role("link", name="활동 사진에 사진 더 넣기").count()
    page.get_by_role("button", name="활동 글 직접 적고 계속").click()
    page.get_by_role("region", name="가정에 보낼 공통 내용").get_by_text(MEMO).wait_for()
    assert len(writes) == 1 and not suggestion_events(note_photo_env)


def test_retry_after_temporary_failure(notebook, note_photo_env):
    page, _, writes, _ = notebook
    page.route("**/note-activities/suggest", lambda r: r.fulfill(
        status=503, json={"error": {"code": "AI_UNAVAILABLE", "message": "[TEST] 일시 오류"}}), times=1)
    page.get_by_role("button", name="사진 속 활동 찾기").click()
    retry = page.get_by_role("button", name="다시 찾기")
    retry.wait_for()
    assert page.get_by_text("포토 에이전트", exact=True).is_visible()
    assert page.get_by_role("button", name="활동 글 직접 적고 계속").is_enabled()
    assert page.get_by_role("link", name="활동 사진에 사진 더 넣기").get_attribute("href") == "/teacher/photos?return=notes"
    retry.click()
    page.get_by_role("list", name="활동 후보").wait_for()
    assert page.get_by_text("포토 에이전트", exact=True).is_visible()
    event, = suggestion_events(note_photo_env)
    assert event["photo_count"] == 1 and event["activity_count"] > 0 and MEMO not in str(event)
    assert len(writes) == 1 and writes[0][1].endswith("/note-activities/suggest")
