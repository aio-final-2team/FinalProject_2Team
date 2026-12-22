"""[TEST] 선택 시험은 실행자가 지정한 외부 도구·모델만 사용해요."""
import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def load_test(relative):
    spec = importlib.util.spec_from_file_location("mt_face_optional_test", ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_screen_without_playwright_path_skips_before_starting_browser(monkeypatch, tmp_path):
    monkeypatch.delenv("PLAYWRIGHT_MODULE", raising=False)
    module = load_test("tests/integration/api/test_mt_face_screen.py")
    monkeypatch.setattr(module.shutil, "which", lambda name: name)
    monkeypatch.setattr(module.Path, "is_file", lambda path: True)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **kw: pytest.fail("브라우저를 시작하면 안 돼요"))
    with pytest.raises(pytest.skip.Exception, match="PLAYWRIGHT_MODULE"):
        module.test_parent_capture_and_enrollment(tmp_path)


@pytest.mark.parametrize("shots,model,skip", [(None, None, True), ("shots", None, True),
                                            (None, "models", True), ("shots", "models", False)])
def test_measurement_requires_both_external_paths(monkeypatch, shots, model, skip):
    for key, value in (("MT_FACE_MEASURE_SHOTS", shots), ("MT_FACE_MODEL_DIR", model)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    module = load_test("tests/integration/db/test_mt_face_measurement.py")
    mark = module.test_same_sample_through_registration_api.pytestmark[0]
    assert mark.name == "skipif"
    assert mark.args[0] is skip
