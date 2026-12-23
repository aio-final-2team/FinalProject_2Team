"""등록 상태는 기존 events에, 얼굴은 기존 갤러리에만 넣어요."""
from contextlib import contextmanager

from sqlalchemy import text

from agents.photos.org_model import forget
from app.core import scope
from app.core.class_photos import pack, unpack
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.consents.consents import _get
from app.modules.feed.feed import record
from app.modules.photos.class_photos import lock_org

# 보호자와 담임이 같은 판정을 봐요. 등록 얼굴이나 등록할 때의 동의가 사라졌으면 이력이 없는 것으로 읽어요.
LATEST = """SELECT c.id AS child_id,c.display_name,e.id,e.detail,e.created_at
    FROM children c LEFT JOIN LATERAL (SELECT * FROM events WHERE org_id=c.org_id
        AND detail->>'feature'='face_enrollment' AND detail->>'child_id'=CAST(c.id AS text)
        ORDER BY id DESC LIMIT 1) e ON (e.detail->>'status'<>'ready' OR EXISTS(SELECT 1 FROM face_gallery g
            WHERE g.org_id=c.org_id AND g.child_id=c.id AND g.source='enrollment'))
        AND EXISTS(SELECT 1 FROM user_consents s WHERE s.id=CAST(e.detail->>'consent_id' AS uuid)
            AND s.org_id=c.org_id AND s.item='child_face' AND s.terms_version=:version)
    WHERE c.org_id=:org AND c.withdrawn_at IS NULL AND """


def classroom(user, classroom_id):
    with transaction() as conn:
        scope.classroom_in_scope(user, classroom_id, connection=conn)
        rows = conn.execute(text(LATEST + "c.classroom_id=:room ORDER BY c.display_name,c.id"),
                            dict(org=user.org_id, room=classroom_id, version=CONSENT_VERSION)).mappings()
        return [(r["child_id"], r["display_name"], r if r["id"] else None) for r in rows]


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
        row = self.conn.execute(text(LATEST + "c.id=:child"), self.key).mappings().one_or_none()
        return row if row and row["id"] else None

    def save(self, status, used, reason=None, missing=None):
        return record(self.conn, self.user, "tool_called", feature="face_enrollment",
                      child_id=str(self.key["child"]), consent_id=self.consent, status=status,
                      used=used, total=0 if status == "none" else 30, reason=reason,
                      **({"missing": missing} if missing else {}))["id"]

    def gallery(self):
        return [unpack(v) for v in self.conn.scalars(text(
            "SELECT embedding FROM face_gallery WHERE org_id=:org AND child_id=:child"), self.key)]

    def replace(self, embeddings):
        forget(self.user.org_id)
        self.conn.execute(text("DELETE FROM face_gallery WHERE org_id=:org AND child_id=:child AND source='enrollment'"), self.key)
        if embeddings:
            self.conn.execute(text("""INSERT INTO face_gallery(org_id,child_id,source,embedding)
                VALUES (:org,:child,'enrollment',:embedding)"""), [{**self.key, "embedding": pack(v)} for v in embeddings])


@contextmanager
def storage(user, child_id):
    with transaction() as conn:
        lock_org(conn, user.org_id)
        yield Repository(conn, user, child_id)
