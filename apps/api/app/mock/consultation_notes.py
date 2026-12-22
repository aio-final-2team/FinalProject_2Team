"""상담 음성 초안은 예약 담임만 다루고, 중복 작업은 한 번만 시작해요."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime

from app.core.constants import CONSENT_VERSION
from app.core.schedule import KST
from app.mock import store
from app.mock.consultation_video import _booking

is_mock = True


def _consented(state, req, org_id, parent):
    child = state.children.get(req.child_id)
    return (parent is not None and parent.role == "parent" and child is not None
            and parent.org_id == child.org_id == req.org_id == org_id
            and parent.id in child.guardian_ids
            and (org_id, parent.id, "ai_processing", CONSENT_VERSION) in state.consents)


def guardian_of(note):
    """분석 직전에 상담을 요청한 보호자가 지금 AI 처리에 동의했으면 그 보호자를 돌려줘요."""
    with store._lock:
        state = store.state()
        req = state.requests[state.bookings[note["booking_id"]].request_id]
        parent = state.users.get(req.requester_id)
        return parent if _consented(state, req, note["org_id"], parent) else None


@contextmanager
def edit(user, booking_id, *, for_upload=False):
    with store._lock:
        booking, req = _booking(user, booking_id)
        state = store.state()
        original = state.consultation_notes.get(booking_id)
        box = {"note": deepcopy(original)}
        if for_upload:
            box["booking_status"] = booking.status
            parent = state.users.get(req.requester_id)
            box["guardian_ai_consent"] = _consented(state, req, user.org_id, parent)
            box["guardian"] = parent
        yield box
        if box["note"] != original:
            state.consultation_notes[booking_id] = box["note"]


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
