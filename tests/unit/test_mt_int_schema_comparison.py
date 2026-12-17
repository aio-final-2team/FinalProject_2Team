"""[TEST] 역사적 왕복 정규화가 타입·열·제약·위험 값을 숨기지 않는다."""

import pytest

from tests.integration.db.test_migrations import request_snapshot, requests_column_order


def test_only_risk_column_position_is_normalized():
    column = "    risk_confidence real,\n"
    before = "CREATE TABLE public.requests (\n    id uuid,\n" + column + "    topic_key text,\n    CONSTRAINT same CHECK (true)\n);\n"
    after = before.replace(column, "").replace("    CONSTRAINT", column + "    CONSTRAINT")
    assert requests_column_order(before) == requests_column_order(after)
    for changed in (after.replace(column, ""), after.replace("real", "double precision"), after.replace("true", "false")):
        assert requests_column_order(before) != requests_column_order(changed)
    assert requests_column_order("unrelated") == "unrelated"


def test_request_snapshot_rejects_populated_risk_columns():
    assert request_snapshot(dict(id=1, risk_reason=None)) == request_snapshot(dict(id=1, risk_confidence=None)) == dict(id=1)
    for row in (dict(risk_reason={"chars": 1}), dict(risk_confidence=0.5)):
        with pytest.raises(AssertionError):
            request_snapshot(row)
