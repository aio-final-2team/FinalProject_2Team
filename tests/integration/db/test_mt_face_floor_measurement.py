"""[TEST] 환경을 지정했을 때만 등록 하한을 비교해요."""
import importlib.util
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest


@pytest.mark.skipif(not all(os.getenv(k) for k in ("MT_FACE_MEASURE_SHOTS", "MT_FACE_MODEL_DIR")),
                    reason="MT_FACE_MEASURE_SHOTS와 MT_FACE_MODEL_DIR을 지정한 실모델 평가에서만 실행해요")
def test_registration_floor_and_isolated_directions(seeded_db, monkeypatch, tmp_path):
    from app.main import app

    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", os.environ["MT_FACE_MODEL_DIR"])
    folder = Path(__file__).resolve().parents[3] / "data/evaluation/photos/2026-12-21_등록_하한_비교"
    spec = importlib.util.spec_from_file_location("floor_measure", folder / "measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = folder / "results.json" if os.getenv("MT_FACE_FLOOR_RECORD") == "1" else tmp_path / "results.json"
    result = module.measure(TestClient(app), seeded_db, os.environ["MT_FACE_MEASURE_SHOTS"],
                            output, os.getenv("MT_FACE_INSIGHT_SITE"))
    assert result["baseline_assert"] and result["common_baseline_assert"]
    assert len(result["policies"]) == len(result["isolated"]) == 4
    for row in result["policies"].values():
        assert row["registered"] + sum(row["failure_counts"].values()) == 21
    for row in result["isolated"].values():
        assert row["other_gallery_unchanged"]
        assert row["registered"] + len(row["failed_keys"]) == 6
    assert json.loads(output.read_text()) == result
    assert result == json.loads((folder / "results.json").read_text())
