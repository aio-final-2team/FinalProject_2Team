"""[TEST] 기록 전용 사건은 events에 남지만 처리 이력·돌봄 이력에는 보이지 않고, 사람 검수 라벨은 길게 보관한다."""

import json
from dataclasses import replace

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query, event_write

from app.core import config, log_policy
from app.mock import seed
from app.modules.memories.saved_answers import find_saved_answer
from app.modules.requests import care, commands
from tests.integration.db.test_cards import BASE, auth, create


@pytest.fixture
def legacy_card(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    rid, cid = create(db_client, "inquiry")
    with seeded_db.connect() as conn:
        # 초안 만드는 중 승인 답을 찾는 단계가 request_id를 붙인 기록 행을 남긴다.
        find_saved_answer(dict(commands.get_request(conn, seed.ORG, rid)))
    return rid, cid


def rows(engine, rid):
    with engine.connect() as conn:
        return conn.execute(event_query("SELECT id,action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id ORDER BY id"),
                            dict(id=rid)).mappings().all()


def test_legacy_timeline_hides_record_only_rows(db_client, seeded_db, legacy_card):
    rid, cid = legacy_card
    stored = rows(seeded_db, rid)
    marked = [row for row in stored if row["detail"].get("record_only")]
    assert marked, "legacy 문의 초안을 만들면 기록 전용 행이 events에 남아야 한다"
    detail = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()
    shown = [event["id"] for event in detail["timeline"]]
    assert shown == [row["id"] for row in stored if not row["detail"].get("record_only")]
    assert not {row["id"] for row in marked} & set(shown)
    assert all("record_only" not in event["detail"] for event in detail["timeline"])


def test_care_history_hides_record_only_rows(seeded_db, legacy_card):
    rid, _ = legacy_card
    with seeded_db.begin() as conn:
        for action, extra in (("checked", log_policy.RECORD_ONLY), ("checked", {})):
            event_write(conn, """INSERT INTO events(org_id,request_id,actor_type,action,detail,secure_detail)
                VALUES (:org,:rid,'system',:action,CAST(:detail AS jsonb),:secure_detail)""",
                dict(org=seed.ORG, rid=rid, action=action, detail=json.dumps(dict(extra, probe="care"))))
        req = commands.get_request(conn, seed.ORG, rid)
        history = care.history(conn, req)
    probes = [row["detail"].get("record_only") for row in history if row["detail"].get("probe") == "care"]
    assert probes == [None]


def test_record_only_row_creates_no_notification(seeded_db, legacy_card):
    rid, _ = legacy_card
    with seeded_db.begin() as conn:
        before = conn.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id"), dict(id=rid))
        req = commands.get_request(conn, seed.ORG, rid)
        from app.modules.requests.events import record
        record(conn, req, "care_updated", **log_policy.RECORD_ONLY)
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id"), dict(id=rid)) == before
