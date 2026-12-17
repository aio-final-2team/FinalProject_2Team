"""[TEST] 얼굴 0건은 리스트·일회용 반복자 모두 자동 전송하지 않아요."""

from app.core.class_photos import can_send_to_ai


def test_empty_face_list_requires_confirmation():
    assert not can_send_to_ai([], set())
    assert not can_send_to_ai(iter(()), {1})
