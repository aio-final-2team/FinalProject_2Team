"""[TEST] 시작·업로드 스풀·변환 재개가 민감 파일의 저장 경계를 지켜요."""

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys

from fastapi import FastAPI, File, UploadFile
from fastapi.testclient import TestClient
import pytest
from starlette.requests import Request

from app.core import sensitive_temp
from app.core.sensitive_upload import SensitiveRoute, SensitiveRequest
from app.maintenance import pii_media
from app.core import media
from tests.unit.test_pii_media_io import jpeg

ROOT = Path(__file__).resolve().parents[2]


def test_keyless_mock_imports_main(tmp_path):
    env = dict(os.environ, DATA_BACKEND="mock", MEDIA_DIR=str(tmp_path / "media"), APP_ENV="development",
               PYTHONPATH=str(ROOT / "apps/api"))
    for key in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY", "TMPDIR"):
        env[key] = ""
    result = subprocess.run([sys.executable, "-c", "from app.main import app; assert app"],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=40)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("path", [None, "", "relative", "/no-such-pii-directory"])
def test_invalid_tmpdir_never_falls_back(monkeypatch, path):
    monkeypatch.setenv("APP_ENV", "production")
    if path is None:
        monkeypatch.delenv("TMPDIR", raising=False)
    else:
        monkeypatch.setenv("TMPDIR", path)
    with pytest.raises((RuntimeError, OSError)):
        sensitive_temp.directory()


def test_deployment_requires_memory_mount(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="메모리"):
        sensitive_temp.directory()
    monkeypatch.setenv("TMPDIR", "/dev/shm")
    assert sensitive_temp.directory() == Path("/dev/shm")


@pytest.mark.parametrize("failure", [PermissionError, OSError])
def test_unwritable_or_full_temp_is_rejected(monkeypatch, tmp_path, failure):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    def fail(**kwargs):
        assert kwargs["dir"] == tmp_path
        raise failure("[TEST] cannot create")
    monkeypatch.setattr(sensitive_temp, "TemporaryFile", fail)
    with pytest.raises(failure):
        sensitive_temp.directory()


def test_fastapi_file_and_explicit_form_spool_only_in_verified_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    app = FastAPI()
    app.router.route_class = SensitiveRoute
    @app.post("/file")
    async def file(file: UploadFile = File(...)):
        assert file.file._rolled
        assert Path(os.readlink(f"/proc/self/fd/{file.file.fileno()}")).parent == tmp_path
        return {"size": len(await file.read())}
    @app.post("/form")
    async def form(request: Request):
        assert isinstance(request, SensitiveRequest)
        async with type(request)(request.scope, request.receive).form(max_files=1) as data:
            upload = data["file"]
            assert upload.file._rolled
            assert Path(os.readlink(f"/proc/self/fd/{upload.file.fileno()}")).parent == tmp_path
            return {"size": len(await upload.read())}
    with TestClient(app) as client:
        for route in ("/file", "/form"):
            response = client.post(route, files={"file": ("test.bin", b"x" * (2 * 1024 * 1024))})
            assert response.status_code == 200 and response.json() == {"size": 2 * 1024 * 1024}
    assert not list(tmp_path.iterdir())


def test_decrypt_resumes_after_later_file_was_repaired(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    known = {name: {"media.feed_photo"} for name in ("a.jpg", "b.jpg")}
    for name in known:
        media.write(name, jpeg(), field="media.feed_photo")
    original = (tmp_path / "b.jpg").read_bytes()
    (tmp_path / "b.jpg").write_bytes(original[:-1])
    assert pii_media.convert("decrypt", known) == dict(converted=1, skipped=0, failed=1)
    (tmp_path / "b.jpg").write_bytes(original)
    assert pii_media.convert("decrypt", known) == dict(converted=1, skipped=1, failed=0)
    assert all((tmp_path / name).read_bytes() == jpeg() for name in known)


@pytest.mark.parametrize("fail", [False, True])
def test_entrypoint_converts_before_seed_and_refuses_failed_conversion(tmp_path, fail):
    log = tmp_path / "calls"
    python = tmp_path / "python"
    python.write_text('''#!/bin/bash
printf '%s\n' "$*" >> "$CALL_LOG"
if [[ "$*" == *pii_media* && "$FAIL_MEDIA" == 1 ]]; then exit 42; fi
''')
    python.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", DATA_BACKEND="db", SEED_DEMO="true",
               CALL_LOG=str(log), FAIL_MEDIA=str(int(fail)), QA_TOOLS="false")
    result = subprocess.run(["bash", str(ROOT / "apps/api/entrypoint.sh"), "true"], env=env,
                            capture_output=True, text=True)
    calls = log.read_text().splitlines()
    assert calls[1:3] == ["-m alembic -c apps/api/alembic.ini upgrade head", "-m app.maintenance.pii_media encrypt"]
    assert result.returncode == (42 if fail else 0)
    assert ("-m db.seeds.demo" in calls) is not fail


@pytest.mark.parametrize("run_in", ["api", "worker"])
def test_db_startup_refuses_missing_tmpdir(monkeypatch, run_in):
    from app.core.config import load_settings
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_MOCK_SMS", "true")  # 시험용 가상 문자, 외부 발송 없음.
    monkeypatch.setenv("DATA_BACKEND", "db")
    monkeypatch.setenv("RUN_IN", run_in)
    monkeypatch.setenv("JWT_SECRET", "[TEST]" + "x" * 40)
    monkeypatch.delenv("TMPDIR", raising=False)
    with pytest.raises(RuntimeError, match="TMPDIR"):
        load_settings()


def test_converter_refuses_mock_ephemeral_key_before_database(monkeypatch, capsys):
    from app.core import field_crypto as crypto
    for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(crypto, "_ephemeral", True)
    crypto.reset_keyring()
    def no_database():
        pytest.fail("[TEST] 키 없는 변환기는 DB를 열면 안 돼요")
    monkeypatch.setattr(pii_media, "transaction", no_database)
    try:
        assert pii_media.main(["encrypt"]) == 1
        assert capsys.readouterr().out == "converted=0 skipped=0 failed=1\n"
    finally:
        crypto.reset_keyring()
