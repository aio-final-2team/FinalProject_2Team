"""[TEST] 요청에 사유 지문만 저장하고 기존 확신 값이 있으면 자동 삭제하지 않는다."""

import json
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.log_policy import fingerprint
from app.core.schedule import KST
from app.mock import seed

PRIVATE = "[TEST] 외부에 남기지 않을 사유"


def test_risk_schema_round_trip(seeded_db, alembic_config):
    def columns():
        return {c["name"] for c in inspect(seeded_db).get_columns("requests")}

    assert "risk_reason" in columns() and "risk_confidence" not in columns()
    command.downgrade(alembic_config, "0039")
    assert "risk_reason" not in columns() and "risk_confidence" in columns()
    with seeded_db.begin() as conn:
        rid = conn.scalar(text("""
            INSERT INTO requests(org_id,requester_id,client_request_id,type,body,risk_confidence,risk_level)
            VALUES (:org,:actor,:key,'complaint','[TEST] 문의',0.5,'uncertain') RETURNING id
        """), dict(org=seed.ORG, actor=seed.PARENT, key=str(uuid4())))
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(text("UPDATE requests SET risk_confidence=2 WHERE id=:id"), dict(id=rid))
    try:
        with pytest.raises(IntegrityError):
            command.upgrade(alembic_config, "head")
        with seeded_db.connect() as conn:
            assert conn.scalar(text("SELECT risk_confidence FROM requests WHERE id=:id"), dict(id=rid)) == 0.5
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE requests SET risk_confidence=NULL WHERE id=:id"), dict(id=rid))
        command.upgrade(alembic_config, "head")
    assert "risk_reason" in columns() and "risk_confidence" not in columns()
    with seeded_db.begin() as conn:
        statement = text("UPDATE requests SET risk_reason=CAST(:reason AS jsonb) WHERE id=:id RETURNING risk_reason")
        valid = fingerprint(PRIVATE)
        for bad in (PRIVATE, {}, dict(valid, text=PRIVATE), dict(valid, sha=PRIVATE), dict(valid, chars=81)):
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.scalar(statement, dict(id=rid, reason=json.dumps(bad)))
        value = conn.scalar(statement, dict(id=rid, reason=json.dumps(valid)))
        assert value == valid and PRIVATE not in str(value)


def test_historical_downgrade_preserves_common_request_fields(seeded_db, alembic_config):
    def rows():
        with seeded_db.connect() as conn:
            return [dict(row) for row in conn.execute(text("SELECT * FROM requests ORDER BY id")).mappings()]

    with seeded_db.begin() as conn:
        for risk in ("normal", "urgent", "uncertain"):
            conn.execute(text("""
                INSERT INTO requests(org_id,requester_id,client_request_id,type,body,risk_level,risk_category)
                VALUES (:org,:actor,:key,'inquiry',:body,:risk,:category)
            """), dict(org=seed.ORG, actor=seed.PARENT, key=str(uuid4()), body=PRIVATE, risk=risk,
                       category="child_safety" if risk == "urgent" else None))
    before = rows()
    assert all(row["risk_reason"] is None for row in before)
    assert PRIVATE not in str([row["risk_reason"] for row in before])
    command.downgrade(alembic_config, "0012")
    try:
        older = rows()
        assert before[0].keys() - older[0].keys() == {"source_note_id", "intent", "risk_reason", "consult_mode", "care_date"}
        assert older[0].keys() - before[0].keys() == {"risk_confidence"}
        common = before[0].keys() & older[0].keys()
        assert [{k: row[k] for k in common} for row in before] == [
            {k: row[k] for k in common} for row in older]
        assert all(row["risk_confidence"] is None for row in older)
    finally:
        command.upgrade(alembic_config, "head")
    # 0067은 다시 올릴 때 투약·귀가의 할 날을 만든 날(한국 시각)로 채워요
    assert rows() == [{**row, "care_date": row["created_at"].astimezone(KST).date()}
                      if row["type"] in ("medication", "pickup") else row for row in before]
