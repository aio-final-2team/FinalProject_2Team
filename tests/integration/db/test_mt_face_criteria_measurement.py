"""[TEST] 같은 실모델 검출 결과로 등록 기준 세 개를 비교해요."""
import importlib.util
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest


@pytest.mark.skipif(not all(os.getenv(k) for k in ("MT_FACE_MEASURE_SHOTS", "MT_FACE_MODEL_DIR")),
                    reason="MT_FACE_MEASURE_SHOTS와 MT_FACE_MODEL_DIR을 지정한 실모델 평가에서만 실행해요")
def test_same_sample_with_three_registration_criteria(seeded_db, monkeypatch, tmp_path):
    from app.main import app

    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", os.environ["MT_FACE_MODEL_DIR"])
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("mt_face_criteria_measure", root / "data/evaluation/photos/2026-12-17_등록_기준비교/measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = Path(os.getenv("MT_FACE_CRITERIA_OUT", tmp_path / "criteria.json"))
    result = module.measure(TestClient(app), seeded_db, os.environ["MT_FACE_MEASURE_SHOTS"],
                            output, os.getenv("MT_FACE_INSIGHT_SITE"))
    assert result["sample"]["children"] == 21
    assert result["sample"]["test_photos"] == 133
    assert len(result["criteria"]) == 3
    for row in result["criteria"]:
        assert row["registered"] + sum(row["failure_counts"].values()) == 21
        assert len(row["registrations"]) == 21
        assert (row["scene_total"], row["blur_total"]) == (221, 53)
    assert result["criteria"][0]["registered"] == 6
    serialized = output.read_text()
    assert json.loads(serialized) == result
    for private in ("embedding", "base64", "data:image", "[TEST]-private", ".jpg", os.environ["MT_FACE_MEASURE_SHOTS"]):
        assert private not in serialized
