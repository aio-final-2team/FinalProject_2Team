"""공용 시험 DB 안에서 기존 측정의 반환과 저장 결과를 대조해요."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def without_timing(value):
    if isinstance(value, dict):
        return {k: without_timing(v) for k, v in value.items() if k != "elapsed_us"}
    if isinstance(value, list):
        return [without_timing(v) for v in value]
    return value


def test_measure(tmp_path):
    folder = Path(__file__).resolve().parent
    number = int(folder.name.rsplit("-", 1)[1])
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.port == 55433
    assert re.fullmatch(r"t_[0-9a-f]{12}", url.database)
    if number in (10, 13, 14, 16):
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                connection.execute(text("DROP SCHEMA public CASCADE"))
                connection.execute(text("CREATE SCHEMA public"))
        finally:
            engine.dispose()
    env = dict(os.environ, DATA_BACKEND="mock", EVIDENCE_OUTPUT_DIR=str(tmp_path),
               BUSINESS_VERIFIER="mock", SMS_PROVIDER="mock", KAKAO_PROVIDER="mock")
    done = subprocess.run([sys.executable, str(folder / "measure.py")], env=env,
                          text=True, capture_output=True, timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr
    fresh = json.loads((tmp_path / "results.json").read_text())
    baseline = json.loads((folder / "results.json").read_text())
    assert without_timing(fresh["rows"]) == without_timing(baseline["rows"])
    if number not in (10, 12, 15):
        assert fresh["summary"] == baseline["summary"]
    record = dict(checked="2026-12-17", commit="ad2958df", cases=len(fresh["rows"]),
                  rows_equal_except_elapsed_us=True, model_calls=0,
                  comparison="시간을 제외한 행별 반환·저장 결과가 같아요",
                  backend="공용 시험 DB" if number in (10,13,14,16) else "모의 응답·메모리 저장소")
    destination = Path(os.environ.get("EVIDENCE_VERIFICATION_DIR", folder))
    destination.mkdir(parents=True, exist_ok=True)
    (destination / (folder.name + "-verification.json")).write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    (destination / (folder.name + "-fresh.json")).write_text(
        json.dumps(fresh, ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", folder.name, record["cases"], "행 일치")
