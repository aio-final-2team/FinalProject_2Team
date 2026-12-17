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
