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


def test_bus_audit_counts_missing_alerts_without_raw_notification_access(roles, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    from app.core import config
    from app.modules.bus import run_audit

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))

    monkeypatch.setenv("DB_APP_URL", roles["app"].url.render_as_string(hide_password=False))
    with roles["app"].connect() as connection:
        route = connection.scalar(text("SELECT id FROM bus_routes WHERE org_id=:org LIMIT 1"), {"org": seed.ORG})
        expected = connection.scalar(text("""SELECT count(*) FROM bus_stop_children a
            JOIN bus_stops s ON s.id=a.stop_id JOIN child_guardians g ON g.child_id=a.child_id AND g.org_id=:org
            JOIN users u ON u.id=g.user_id AND u.org_id=g.org_id AND u.role='parent' AND u.is_active
            WHERE s.route_id=:route AND a.direction='outbound'"""), {"org": seed.ORG, "route": route})
    assert route is not None and expected > 0
    calls = []
    monkeypatch.setattr(run_audit, "logging", SimpleNamespace(getLogger=lambda _: SimpleNamespace(info=lambda *args: calls.append(args))))
    run = dict(id=uuid4(), org_id=seed.ORG, route_id=route, direction="outbound", status="ended", _errors={})
    with roles["bus"].begin() as connection:
        run_audit.finished(connection, run)
    assert len(calls) == 1 and calls[0][-1] == expected
