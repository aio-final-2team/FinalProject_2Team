"""행당 측정의 단위·실제 호출 수집·DB 없는 연산 범위를 검증해요."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core import field_crypto as crypto, pii_fields as pii
from tools import pii_perf


def test_operation_cost_units_and_invalid_empty_measurement(monkeypatch):
    calls = []

    def repeat(batch, *, number, repeat):
        assert (number, repeat) == (1000, 3)
        batch()
        return [.004, .008, .006]

    monkeypatch.setattr(pii_perf, "repeat", repeat)
    result = pii_perf.operation_cost(calls.append, [1, 2], rounds=3)
    assert result == {"rounds_us_per_row": [2, 4, 3], "median_us_per_row": 3}
    assert calls == [1, 2, 1, 2]
    for rows, iterations, rounds in [([], 1, 3), ([1], 0, 3), ([1], 1, 2)]:
        with pytest.raises(ValueError):
            pii_perf.operation_cost(calls.append, rows, iterations=iterations, rounds=rounds)


def test_primitives_cover_encryption_and_indexes_without_a_db():
    result = pii_perf.primitive_costs(iterations=1, rounds=3)
    assert set(result) == {"children", "users", "accounts", "phone_verifications", "invites", "notifications.dedupe_key"}
    assert result["children"]["encrypted_columns"] == 2
    assert result["accounts"]["index_columns"] == 2
    assert set(result["accounts"]["operations"]) == {"encrypt", "decrypt", "blind_index", "read_row", "write_row"}
    assert set(result["notifications.dedupe_key"]["operations"]) == {"blind_index"}
    for row in result.values():
        for cost in row["operations"].values():
            assert len(cost["rounds_us_per_row"]) == 3
            assert cost["median_us_per_row"] > 0
    assert "enc:v1:" not in str(result)
    assert "010-0000-4321" not in str(result)


def test_inventory_counts_auth_endpoint_aliases_and_nulls_and_restores_hooks():
    import fastapi.dependencies.utils as dependencies
    import fastapi.routing as routing

    original = routing.run_in_threadpool, dependencies.run_in_threadpool
    stored = pii.write_row({"display_name": "[TEST] 교사"}, "users")
    child = crypto.encrypt("[TEST] 아이", field="children.display_name")

    class Client:
        def get(self, path, headers):
            async def request():
                assert await dependencies.run_in_threadpool(pii.read_row, stored, "users") == {"display_name": "[TEST] 교사"}
                assert await routing.run_in_threadpool(pii.read_row, {"child": child, "requester": None},
                    child="children.display_name", requester="users.display_name") == {"child": "[TEST] 아이", "requester": None}
            asyncio.run(request())
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"items": [1]}, content=b"[TEST]")

    result = pii_perf.row_inventory(Client(), {"sample": "/sample"}, {})["sample"]
    # E2b의 read_value → decode_value는 NULL을 decrypt 호출 전에 그대로 반환해요.
    assert result["calls"] == {"decrypt": 2, "decrypt_nonnull": 2}
    assert sum(len(group["rows"]) for group in result["groups"]) == 2
    assert result["groups"][1]["fields"] == {"child": "children.display_name", "requester": "users.display_name"}
    assert (routing.run_in_threadpool, dependencies.run_in_threadpool) == original

    class Broken:
        def get(self, *args, **kwargs):
            raise RuntimeError("[TEST] failed")

    with pytest.raises(RuntimeError):
        pii_perf.row_inventory(Broken(), {"sample": "/sample"}, {})
    assert (routing.run_in_threadpool, dependencies.run_in_threadpool) == original


def test_screen_costs_use_observed_rows_and_reject_missing_calls_or_changed_http(monkeypatch, tmp_path):
    from app.core import db
    from sqlalchemy import event

    row = pii.write_row({"display_name": "[TEST] 아이"}, "children")
    inventory = {"roster": {"items": 2, "response_sha256": "same", "calls": {"decrypt_nonnull": 2},
        "groups": [{"table": "children", "aliases": {}, "fields": {"display_name": "children.display_name"},
                    "source": ("[TEST]", 1, "sample"), "rows": [row, row]}]}}
    pairs = [{"current": {"roster": {"items": 2, "response_sha256": "same", "p95_ms": value}},
              "baseline": {"roster": {"p95_ms": 100}}, "change_percent": {"roster": value - 100}}
             for value in (110, 50, 130)]
    source = tmp_path / "http.json"
    source.write_text(json.dumps({"rounds": pairs}))
    hooks = []
    monkeypatch.setattr(event, "listen", lambda engine, name, hook: hooks.append(hook))
    monkeypatch.setattr(event, "remove", lambda engine, name, hook: hooks.remove(hook))
    monkeypatch.setattr(db, "get_engine", lambda: None)
    monkeypatch.setattr(pii_perf, "snapshot", lambda: {})
    monkeypatch.setattr(pii_perf, "row_inventory", lambda *args: inventory)
    monkeypatch.setattr(pii_perf, "primitive_costs", lambda **kwargs: {})
    monkeypatch.setattr(pii_perf, "operation_cost", lambda operation, rows, **kwargs: {
        "median_us_per_row": .25 if operation is dict else 2.25, "rounds_us_per_row": []})
    result = pii_perf.screen_costs(None, {}, {}, source)["screens"]["roster"]
    assert result["estimated_extra_ms"] == pytest.approx(.004)
    assert result["http_median_delta_ms"] == 10
    assert result["http_to_micro_ratio"] == pytest.approx(2500)
    assert result["same_direction"] is True
    assert hooks == []
    inventory["roster"]["calls"]["decrypt_nonnull"] = 3
    with pytest.raises(ValueError, match="행 밖"):
        pii_perf.screen_costs(None, {}, {}, source)
    assert hooks == []
    inventory["roster"]["items"] = 99
    with pytest.raises(ValueError, match="HTTP 원본"):
        pii_perf.screen_costs(None, {}, {}, source)
    assert hooks == []

    def attempts_query(**kwargs):
        hooks[0]()

    monkeypatch.setattr(pii_perf, "primitive_costs", attempts_query)
    with pytest.raises(AssertionError, match="DB를 조회"):
        pii_perf.screen_costs(None, {}, {}, source)
    assert hooks == []
