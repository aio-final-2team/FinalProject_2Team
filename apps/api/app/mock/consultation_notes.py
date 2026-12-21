"""가상 음성 초안도 예약 담임만 다루고, 중복 작업은 한 번만 시작해요."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime

from app.core.schedule import KST
from app.mock import store
from app.mock.consultation_video import _booking

is_mock = True


@contextmanager
def edit(user, booking_id):
    with store._lock:
        _booking(user, booking_id)
        original = store.state().consultation_notes.get(booking_id)
        box = {"note": deepcopy(original)}
        yield box
        if box["note"] != original:
            store.state().consultation_notes[booking_id] = box["note"]


def claim(note_id):
    with store._lock:
        note = next((n for n in store.state().consultation_notes.values() if n["id"] == note_id), None)
        if note is None or note["status"] != "pending":
            return None
        # DB와 같이 권한 회복 전 pending 유지, 5분 후 재업로드·7일 만료 정책이에요.
        authorize(note)
        note.update(status="processing", updated_at=datetime.now(KST))
        return deepcopy(note)


def finish(note_id, *, pending=False, **changes):
    with store._lock:
        note = next((n for n in store.state().consultation_notes.values() if n["id"] == note_id), None)
        if note and note["status"] == ("pending" if pending else "processing"):
            note.update(deepcopy(changes), updated_at=datetime.now(KST))


def expire(keep):
    before = datetime.now(KST) - keep
    with store._lock:
        notes = store.state().consultation_notes
        old = [key for key, note in notes.items() if note["status"] != "confirmed" and note["created_at"] < before]
        return [name for name in (notes.pop(key)["audio_path"] for key in old) if name]


def authorize(note):
    from app.mock import consents
    with store._lock:
        user = store.get_member(note["created_by"])
        if not user or not user.is_active or user.org_id != note["org_id"]:
            raise PermissionError("예약 담임 권한이 만료됐어요")
        booking, req = _booking(user, note["booking_id"])
        child = store.state().children.get(req.child_id)
        if booking.status != "confirmed" or not child:
            raise PermissionError("상담 대상이 없어요")
        store.classroom_in_scope(user, child.classroom_id)
        if not consents.get(user)["complete"] or not any(row["child_id"] == child.id and row["complete"]
                for row in consents.classroom(user, child.classroom_id)["items"]):
            raise PermissionError("상담 대상의 현재 동의가 필요해요")
