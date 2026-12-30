"""[TEST] 퇴소한 아이는 다시 초대할 수 없고, 연결이 남아 있어도 얼굴 등록·조회·삭제를 거절해요."""
from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed
from tests.integration.db.test_mt_face_security import account_for_parent
from tests.integration.db.test_mt_face_enrollment import (
    URL, auth, client as client, enrolled, upload,
)


def test_withdrawn_child_cannot_be_invited_or_enrolled(client):
    from app.maintenance.withdraw_child import run
    account = account_for_parent()
    with transaction() as conn:
        run(conn, seed.CHILD)
    assert client.get(URL, headers=auth()).status_code == 403
    invite = client.post("/api/v1/invites", headers=auth(seed.TEACHER), json={
        "kind": "guardian", "phone": account.phone, "child_id": str(seed.CHILD), "relation": "mother"})
    assert invite.status_code == 404, invite.text
    # 연결이 남아 있더라도 얼굴은 등록되지 않아야 해요
    with transaction() as conn:
        conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'mother')"),
                     {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT})
    response = upload(client)
    with transaction() as conn:
        withdrawn = conn.scalar(text("SELECT withdrawn_at IS NOT NULL FROM children WHERE id=:child"), {"child": seed.CHILD})
    print(f"[TEST] R2 invite=404 withdrawn={withdrawn} upload={response.status_code} enrollment={len(enrolled())}")
    assert response.status_code == 403 and not enrolled()
    for method in ("get", "delete"):
        assert getattr(client, method)(URL, headers=auth()).status_code == 403
