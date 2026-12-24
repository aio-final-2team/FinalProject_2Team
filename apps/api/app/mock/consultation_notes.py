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


def child_guardians(org_id, child_id):
    """지금 AI 처리에 동의한 그 아이의 보호자들이에요."""
    state = store.state()
    return [state.users[uid] for uid in state.children[child_id].guardian_ids
            if uid in state.users and (org_id, uid, "ai_processing", CONSENT_VERSION) in state.consents]


def guardian_of(note):
    """분석 직전에 상담을 요청한 보호자가 지금 AI 처리에 동의했으면 그 보호자를 돌려줘요."""
    with store._lock:
        state = store.state()
        req = state.requests[state.bookings[note["booking_id"]].request_id]
        parent = state.users.get(req.requester_id)
        return parent if _consented(state, req, note["org_id"], parent) else None


def other_child_names(note):
    with store._lock:
        state = store.state()
        own = state.requests[state.bookings[note["booking_id"]].request_id].child_id
        return [c.display_name for c in state.children.values() if c.org_id == note["org_id"] and c.id != own]


@contextmanager
def edit(user, booking_id, *, for_upload=False):
    with store._lock:
        booking, req = _booking(user, booking_id)
        state = store.state()
        original = state.consultation_notes.get(booking_id)
        box = {"note": deepcopy(original)}
        if for_upload:
            box["booking"] = booking.__dict__
            parent = state.users.get(req.requester_id)
            box["guardian_ai_consent"] = _consented(state, req, user.org_id, parent)
            box["guardian"] = parent
        yield box
        if "recording_started_at" in box:
            booking.recording_started_at = since = box["recording_started_at"]
            store.add_event(req, "consultation_recording_changed", actor_type="user", actor_id=user.id,
                            booking_id=str(booking_id), recording=since is not None)
        if box["note"] != original:
            state.consultation_notes[booking_id] = box["note"]


def claim(note_id):
    with store._lock:
        note = next((n for n in store.state().consultation_notes.values() if n["id"] == note_id), None)
        if note is None:
            return None
        if (note["ai_original"] or {}).get("adding") == "pending":
            note["ai_original"]["adding"] = "processing"
        elif note["status"] == "pending":
            note["status"] = "processing"
        else:
            return None
        note["updated_at"] = datetime.now(KST)
        return deepcopy(note)


def finish(claimed, **changes):
    with store._lock:
        note = next((n for n in store.state().consultation_notes.values()
                     if (n["id"], n["audio_path"]) == (claimed["id"], claimed["audio_path"])), None)
        if note and "processing" in (note["status"], (note["ai_original"] or {}).get("adding")):
            note.update(deepcopy(changes), updated_at=datetime.now(KST))


def expire(keep):
    before = datetime.now(KST) - keep
    with store._lock:
        notes = store.state().consultation_notes
        old = [key for key, note in notes.items() if note["status"] != "confirmed" and note["created_at"] < before]
        return [name for name in (notes.pop(key)["audio_path"] for key in old) if name]
