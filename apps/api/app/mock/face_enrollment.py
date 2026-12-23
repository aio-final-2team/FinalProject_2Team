"""메모리 데모도 등록·취소에 DB와 같은 규칙을 써요."""
from contextlib import contextmanager
from uuid import uuid4

from agents.photos.org_model import forget
from app.core.class_photos import pack, unpack
from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError
from app.mock import consents, store
from app.mock.feed import record


def _withdrawn(org, child_id):
    return any(e.org_id == org and e.action == "photo_scope_changed" and e.detail.get("child_id") == str(child_id)
               and e.detail.get("withdrawn") for e in store.state().events)


def _latest(org, child_id):
    event = next((e for e in reversed(store.state().events) if e.org_id == org
                  and e.detail.get("feature") == "face_enrollment" and e.detail.get("child_id") == str(child_id)), None)
    if event and event.detail["status"] == "ready" and not any(g["child_id"] == child_id and g["source"] == "enrollment"
                                                              for g in store.state().face_gallery.values()):
        return None
    if event and event.detail["consent_id"] in {str(at) for (row_org, _, item, ver), at in store.state().consents.items()
                                              if (row_org, item, ver) == (org, "child_face", CONSENT_VERSION)}:
        return event.__dict__


def classroom(user, classroom_id):
    with store._lock:
        return [(c.id, c.display_name, _latest(user.org_id, c.id))
                for c in sorted(store.classroom_children(user, classroom_id), key=lambda c: (c.display_name, c.id))
                if not _withdrawn(user.org_id, c.id)]


class Repository:
    def __init__(self, user, child_id):
        self.user, self.child = user, child_id
        child = store.state().children.get(child_id)
        if user.role != "parent" or not child or child.org_id != user.org_id or user.id not in child.guardian_ids or _withdrawn(user.org_id, child_id):
            raise ApiError(403, "FORBIDDEN_ROLE")
        if not any(i["item"] == "child_face" and i["agreed_at"] is not None for i in consents.get(user)["items"]):
            raise ApiError(403, "CONSENT_REQUIRED")
        self.consent = str(store.state().consents[(user.org_id, user.id, "child_face", CONSENT_VERSION)])

    def latest(self):
        return _latest(self.user.org_id, self.child)

    def save(self, status, used, reason=None, missing=None):
        return record(self.user, "tool_called", feature="face_enrollment", child_id=str(self.child),
                      consent_id=self.consent, status=status, used=used,
                      total=0 if status == "none" else 30, reason=reason,
                      **({"missing": missing} if missing else {})).id

    def gallery(self):
        return [unpack(g["embedding"]) for g in store.state().face_gallery.values()
                if g["org_id"] == self.user.org_id and g["child_id"] == self.child]

    def replace(self, embeddings):
        forget(self.user.org_id)
        state = store.state()
        state.face_gallery = {k: g for k, g in state.face_gallery.items()
                              if not (g["org_id"] == self.user.org_id and g["child_id"] == self.child and g["source"] == "enrollment")}
        for emb in embeddings:
            key = uuid4()
            state.face_gallery[key] = dict(id=key, org_id=self.user.org_id, child_id=self.child,
                                           source="enrollment", embedding=pack(emb), source_face_id=None)


@contextmanager
def storage(user, child_id):
    with store._lock:
        yield Repository(user, child_id)
