"""등록 상태는 기존 events에, 얼굴은 기존 갤러리에만 넣어요."""
from contextlib import contextmanager

from sqlalchemy import text

from app.core.pii_fields import event_query

from agents.photos.org_model import forget
from app.core.class_photos import open_embedding, pack, seal_embedding, unpack
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.consents.consents import _get
from app.modules.feed.feed import record
from app.modules.photos.class_photos import lock_org


class Repository:
    def __init__(self, conn, user, child_id):
        self.conn, self.user = conn, user
        self.key = dict(org=user.org_id, child=child_id, user=user.id, version=CONSENT_VERSION)
        linked = conn.scalar(text("""SELECT EXISTS (SELECT 1 FROM child_guardians g
            JOIN children c ON (c.id,c.org_id)=(g.child_id,g.org_id)
            WHERE g.org_id=:org AND g.child_id=:child AND g.user_id=:user
                AND c.withdrawn_at IS NULL)"""), self.key)
        if user.role != "parent" or not linked:
            raise ApiError(403, "FORBIDDEN_ROLE")
        agreed = _get(conn, user)
        if not any(i["item"] == "child_face" and i["agreed_at"] is not None for i in agreed["items"]):
            raise ApiError(403, "CONSENT_REQUIRED")
        self.consent = str(conn.scalar(text("""SELECT id FROM user_consents WHERE org_id=:org
            AND user_id=:user AND terms_version=:version AND item='child_face' FOR SHARE"""), self.key))
        if self.consent == "None":
            raise ApiError(403, "CONSENT_REQUIRED")

    def latest(self):
        row = self.conn.execute(event_query("""SELECT e.*,jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS restored FROM events e WHERE org_id=:org
            AND detail->>'feature'='face_enrollment' AND detail->>'child_id'=CAST(:child AS text)
            ORDER BY id DESC LIMIT 1""", columns=("restored",)), self.key).mappings().one_or_none()
        if row:
            row = dict(row)
            row["detail"] = row.pop("restored")
        if row and row["detail"]["status"] == "ready" and not self.conn.scalar(text("""SELECT EXISTS(
            SELECT 1 FROM face_gallery WHERE org_id=:org AND child_id=:child AND source='enrollment')"""), self.key):
            return None
        if row and self.conn.scalar(text("SELECT EXISTS(SELECT 1 FROM user_consents WHERE id=CAST(:id AS uuid))"),
                                    {"id": row["detail"]["consent_id"]}):
            return row

    def save(self, status, used, reason=None):
        return record(self.conn, self.user, "tool_called", feature="face_enrollment",
                      child_id=str(self.key["child"]), consent_id=self.consent, status=status,
                      used=used, total=0 if status == "none" else 30, reason=reason)["id"]

    def gallery(self):
        return [unpack(open_embedding(v, table="face_gallery")) for v in self.conn.scalars(text(
            "SELECT embedding FROM face_gallery WHERE org_id=:org AND child_id=:child"), self.key)]

    def replace(self, embeddings):
        forget(self.user.org_id)
        self.conn.execute(text("DELETE FROM face_gallery WHERE org_id=:org AND child_id=:child AND source='enrollment'"), self.key)
        if embeddings:
            self.conn.execute(text("""INSERT INTO face_gallery(org_id,child_id,source,embedding)
                VALUES (:org,:child,'enrollment',:embedding)"""), [{**self.key, "embedding": seal_embedding(pack(v), table="face_gallery")} for v in embeddings])


@contextmanager
def storage(user, child_id):
    with transaction() as conn:
        lock_org(conn, user.org_id)
        yield Repository(conn, user, child_id)
