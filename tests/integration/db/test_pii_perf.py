"""실제 HTTP와 실제 격리 DB로 기준판 대비 p95를 측정해요."""

import json
import os
from pathlib import Path

import pytest

from tools.pii_perf import compare


def test_api_p95_against_plaintext_baseline(db_engine):
    baseline = os.getenv("PII_PERF_BASELINE")
    if not baseline:
        pytest.skip("기준 커밋 사본 경로 PII_PERF_BASELINE이 필요해요")
    result = compare(Path(baseline), Path(__file__).resolve().parents[3], reverse=os.getenv("PII_PERF_REVERSE") == "1")
    output = os.getenv("PII_PERF_OUTPUT")
    if output:
        Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    for pair in result["rounds"]:
        for api in pair["baseline"]:
            for field in ("items", "response_fields", "response_sha256"):
                assert pair["baseline"][api][field] == pair["current"][api][field]
    assert all(change <= 30 for change in result["change_percent"].values()), result["change_percent"]
