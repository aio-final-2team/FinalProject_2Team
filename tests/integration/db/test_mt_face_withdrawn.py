"""[TEST] 퇴소 뒤 초대로 다시 연결해도 등록·조회·삭제를 거절해요."""
from sqlalchemy import text

from app.core.account_auth import issue_account_token
from app.core.db import transaction
from app.core.pii_fields import read_value
from app.mock import seed
from tests.integration.db.test_mt_face_security import account_for_parent
from tests.integration.db.test_mt_face_enrollment import (
    URL, auth, client as client, enrolled, upload,
)


def test_withdrawn_child_cannot_be_enrolled_after_invite(client):
    from app.maintenance.withdraw_child import run
    account = account_for_parent()
    with transaction() as conn:
        run(conn, seed.CHILD)
        birthday = str(read_value(conn.scalar(text("SELECT birth_date FROM children WHERE id=:child"), {"child": seed.CHILD}), "children.birth_date"))
    assert client.get(URL, headers=auth()).status_code == 403
    invite = client.post("/api/v1/invites", headers=auth(seed.TEACHER), json={
        "kind": "guardian", "phone": account.phone, "child_id": str(seed.CHILD), "relation": "mother"})
    assert invite.status_code == 201, invite.text
    joined = client.post("/api/v1/signup/join", headers={"Authorization": "Bearer " + issue_account_token(account)},
                         json={"code": invite.json()["dev_code"], "child_birth_date": birthday})
    assert joined.status_code == 202, joined.text
    approved = client.post(f"/api/v1/join-requests/{joined.json()['join_request']['id']}/approve", headers=auth(seed.TEACHER))
    assert approved.status_code == 200, approved.text
    response = upload(client)
    with transaction() as conn:
        withdrawn = conn.scalar(text("SELECT withdrawn_at IS NOT NULL FROM children WHERE id=:child"), {"child": seed.CHILD})
    print(f"[TEST] R2 invite=201 join=202 approve=200 withdrawn={withdrawn} upload={response.status_code} enrollment={len(enrolled())}")
    assert response.status_code == 403 and not enrolled()
    for method in ("get", "delete"):
        assert getattr(client, method)(URL, headers=auth()).status_code == 403
