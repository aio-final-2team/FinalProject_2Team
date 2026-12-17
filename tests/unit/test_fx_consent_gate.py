"""[TEST] 명부·동의·사진별 확인이 갖춰졌을 때만 AI 전송을 허용해요."""

from app.core.class_photos import can_send_to_ai, photo_send_check


def test_empty_face_list_requires_confirmation():
    assert not can_send_to_ai([], set())
    assert not can_send_to_ai(iter(()), {1})


def test_no_roster_cannot_authorize_automatic_tags():
    assert not can_send_to_ai([{"child_id": 1}], {1})


def test_every_face_must_be_confirmed_by_a_class_teacher_if_a_reference_is_missing():
    scope = dict(classroom_children={1, 2, 3}, gallery_children={1, 2}, face_consented={1, 2, 3}, teacher_ids={10})
    first = {"child_id": 1, "decided_by": 10}
    second = {"child_id": 2, "decided_by": None}
    assert not can_send_to_ai(iter([first, second]), {1, 2, 3}, **scope)
    assert not can_send_to_ai([first, dict(second, decided_by=11)], {1, 2, 3}, **scope)
    assert can_send_to_ai([first, dict(second, decided_by=10)], {1, 2, 3}, **scope)
    assert not can_send_to_ai([first, dict(second, child_id=None, decided_by=10)], {1, 2, 3}, **scope)
    assert not can_send_to_ai([first], {2, 3}, **scope)
    assert not can_send_to_ai([dict(first, child_id=4)], {1, 2, 3, 4}, **scope)
    scope["gallery_children"].add(3)
    assert can_send_to_ai([second], {1, 2, 3}, **scope)
    scope["face_consented"].remove(3)
    assert not can_send_to_ai([second], {1, 2, 3}, **scope)
    assert not can_send_to_ai([dict(first, child_id=3)], {1, 2, 3}, **scope)


def test_only_teachers_for_this_class_can_confirm_faces_or_an_empty_photo():
    teachers = [{"id": 10, "classrooms": [{"id": "100"}]}, {"id": 11, "classrooms": [{"id": 101}]}]
    check = photo_send_check(100, {1: {"classroom_id": 100}}, {1}, {1}, set(), teachers, {"a": 10, "b": 11})
    assert check("a", [])
    assert not check("b", [])
    assert not check("a", [{"child_id": None, "decided_by": 10}])
    assert not check("a", [{"child_id": 1, "decided_by": 11}])
    assert check("b", [{"child_id": 1, "decided_by": 10}])
