"""[TEST] 요청에 사유 지문만 저장하고 기존 확신 값이 있으면 자동 삭제하지 않는다."""

import json
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.log_policy import fingerprint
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
