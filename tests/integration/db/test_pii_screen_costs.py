"""같은 가상 원에서 실제 처리 행 수를 모으고 DB 없는 비용을 환산해요."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_current_row_costs_match_http_fixture_and_keep_raw_measurements(db_engine):
    source = os.getenv("PII_PERF_HTTP_RESULTS")
    if not source:
        pytest.skip("대조할 3쌍 HTTP 원본 PII_PERF_HTTP_RESULTS가 필요해요")
    root = Path(__file__).resolve().parents[3]
    output = subprocess.run([sys.executable, str(root / "tools/pii_perf.py"), "--micro", "--http-results", source],
                            cwd=root, check=False, capture_output=True, text=True)
    assert output.returncode == 0, output.stderr
    result = json.loads(output.stdout)
    destination = os.getenv("PII_PERF_MICRO_OUTPUT")
    if destination:
        Path(destination).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    assert result["http_source_sha256"] == hashlib.sha256(Path(source).read_bytes()).hexdigest()
    assert result["micro_db_queries"] == 0
    assert (result["iterations"], result["rounds"]) == (1000, 5)
    assert {name: item["items"] for name, item in result["screens"].items()} == {"roster": 20, "notes": 20, "inbox": 9}
    for item in result["screens"].values():
        assert item["processed_rows"] >= 1
        assert item["nonnull_cells"] == item["calls"]["decrypt_nonnull"]
        assert item["calls"].get("encrypt", 0) == item["calls"].get("blind_index", 0) == 0
        assert item["estimated_extra_ms"] == pytest.approx(sum(group["extra_ms"] for group in item["groups"]))
        assert len(item["http_delta_rounds_ms"]) == 3
        for group in item["groups"]:
            assert len(group["read_row"]["rounds_us_per_row"]) == 5
            assert group["nonnull_cells"] <= group["rows"] * group["columns_per_row"]
    assert "enc:v1:" not in json.dumps(result)
    assert "010-0000-4321" not in json.dumps(result)
