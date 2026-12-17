"""[TEST] #522와 같은 가상 JPEG를 실제 등록 API에 넣는 선택형 실모델 평가예요."""
import importlib.util
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest


@pytest.mark.skipif(not all(os.getenv(key) for key in ("MT_FACE_MEASURE_SHOTS", "MT_FACE_MODEL_DIR")),
                    reason="MT_FACE_MEASURE_SHOTS와 MT_FACE_MODEL_DIR을 지정한 실모델 평가에서만 실행해요")
def test_same_sample_through_registration_api(seeded_db, monkeypatch, tmp_path):
    shots = os.getenv("MT_FACE_MEASURE_SHOTS")
    from app.main import app
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", os.environ["MT_FACE_MODEL_DIR"])
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("mt_face_measure", root / "data/evaluation/photos/2026-12-17_등록_API/measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    artifact = module.measure(TestClient(app), seeded_db, shots,
                              os.getenv("MT_FACE_MEASURE_OUT", tmp_path / "result.json"),
                              os.getenv("MT_FACE_INSIGHT_SITE"))
    assert artifact["sample"]["test_photos"] == 133
    assert artifact["api"]["scene_total"] == 221
    assert any(r["status"] == "ready" for r in artifact["registrations"])
    assert all(r["gallery"] in (2, 7) for r in artifact["registrations"])
