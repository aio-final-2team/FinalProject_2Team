"""분리된 운행 자격으로 암호문 알림을 저장하고 앱 HTTP에서 원문을 읽어요."""

from uuid import uuid4

from sqlalchemy import text

from app import backend
from app.core import db, users
from app.core.auth import issue_token
from app.core.constants import notification_title
from app.mock import seed
from app.modules.notifications import notifications
from test_pii_roles import roles as roles


def test_bus_notification_is_encrypted_and_readable_through_app_api(roles, db_client, monkeypatch):
    parent = users.get_user(seed.PARENT)
    headers = {"Authorization": "Bearer " + issue_token(parent)}
    for role in ("app", "bus"):
        monkeypatch.setenv(f"DB_{role.upper()}_URL", roles[role].url.render_as_string(hide_password=False))
    monkeypatch.setattr(db, "get_engine", lambda: roles["app"])
    monkeypatch.setattr(backend, "notifications", notifications)
    key, body = "[TEST] bus:" + uuid4().hex, "[TEST] 평문검사-버스 알림 본문"
    with roles["bus"].begin() as connection:
        event = dict(id=1, org_id=seed.ORG, card_id=None,
                     created_at=connection.scalar(text("SELECT now()")))
        notifications.enqueue(connection, event, None, seed.PARENT, "bus_arriving", body, dedupe_key=key)
        notifications.enqueue(connection, event, None, seed.PARENT, "bus_arriving", body, dedupe_key=key)
    with roles["app"].connect() as connection:
        row = connection.execute(text("SELECT id,title,body FROM notifications WHERE dedupe_key=:key"),
                                 {"key": key}).mappings().one()
        assert row["title"].startswith("enc:v1:") and row["body"].startswith("enc:v1:")
        assert body not in row["body"]
    response = db_client.get("/api/v1/notifications", headers=headers)
    assert response.status_code == 200, response.text
    item = next(item for item in response.json()["items"] if str(item["id"]) == str(row["id"]))
    assert item["title"] == notification_title("bus_arriving") and item["body"] == body
