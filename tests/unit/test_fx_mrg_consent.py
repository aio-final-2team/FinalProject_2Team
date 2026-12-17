"""[TEST] 비교용 A의 사진도 반 전체의 기준 얼굴과 동의를 전송 판정에 넘겨요."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

from sqlalchemy import text

from agents.compare.design_a.ports import Ports
from app.core import class_photos
from app.mock import seed
from tests.unit.test_compare_design_a_tools import EVENT, STAFF, restored as restored


def test_photo_check_uses_all_classmates_and_current_teachers(restored, monkeypatch):
    scope = replace(STAFF, now=STAFF.now - timedelta(days=1))
    reader = Ports(scope, restored, EVENT, "photo")
    with restored.begin() as conn:
        roster = set(conn.scalars(text("SELECT id FROM public.children WHERE org_id=:org AND classroom_id=:class"),
                                  reader.params))
        conn.execute(text("DELETE FROM design_a.face_gallery WHERE child_id=:id"), {"id": seed.CHILD})
    check = Mock(return_value=False)
    monkeypatch.setattr(class_photos, "can_send_to_ai", check, raising=False)
    photos = reader.photo_results()
    assert photos and len(photos) == check.call_count
    assert all(not photo["ai_allowed"] for photo in photos)
    for args, context in check.call_args_list:
        assert context["classroom_children"] == roster
        assert seed.CHILD in roster and seed.CHILD not in context["gallery_children"]
        assert seed.CHILD in args[1] and seed.CHILD in context["face_consented"]
        assert seed.TEACHER in context["teacher_ids"] and seed.TEACHER_OTHER not in context["teacher_ids"]
        assert all("decided_by" in face for face in args[0])


def test_no_photo_transfer_without_consent_check(restored, monkeypatch):
    monkeypatch.delattr(class_photos, "can_send_to_ai", raising=False)
    scope = replace(STAFF, now=STAFF.now - timedelta(days=1))
    photos = Ports(scope, restored, EVENT, "photo").photo_results()
    assert photos and all(not photo["ai_allowed"] for photo in photos)
