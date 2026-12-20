"""[TEST] 기동 변환의 허용 경계·읽기 전용 검증·재시작과 실제 업로드 스풀."""

from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app.core import media, sensitive_temp, sensitive_upload
from app.maintenance import pii_media
from app.mock import seed
from tests.unit.test_pii_media_io import jpeg


@pytest.fixture
def volume(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path / "media")))
    return Path(media.settings.media_dir)


def test_startup_missing_volume_or_files_and_orphan_do_not_block(volume):
    errors = {}
    assert pii_media.convert("encrypt", {"missing.jpg": {"media.feed_photo"}}, startup=True,
                             errors=errors)["failed"] == 0
    assert errors == {"missing_file": 1}
    volume.mkdir()
    (volume / "orphan.jpg").write_bytes(jpeg())
    errors = {}
    assert pii_media.convert("encrypt", {}, startup=True, errors=errors)["failed"] == 0
    assert errors == {"unknown_file": 1}
    assert (volume / "orphan.jpg").read_bytes() == jpeg()


def test_second_start_only_reads_header_and_verify_authenticates(monkeypatch, volume):
    media.write("photo.jpg", jpeg(), field="media.feed_photo")
    known = {"photo.jpg": {"media.feed_photo"}}
    original_open = Path.open
    sizes = []
    class HeaderOnly:
        def __enter__(self):
            self.handle = original_open(volume / "photo.jpg", "rb")
            return self
        def read(self, size):
            sizes.append(size)
            assert size == 4
            return self.handle.read(size)
        def __exit__(self, *args):
            self.handle.close()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", lambda *a, **kw: HeaderOnly())
        patch.setattr(pii_media, "decrypt_bytes", lambda *a, **kw: pytest.fail("[TEST] 기동 복호화 금지"))
        patch.setattr(pii_media, "validate", lambda *a: pytest.fail("[TEST] 기동 이미지 검사 금지"))
        assert pii_media.convert("encrypt", known, startup=True) == dict(converted=0, skipped=1, failed=0)
    assert sizes == [4]
    before = (volume / "photo.jpg").read_bytes()
    assert pii_media.convert("verify", known) == dict(converted=0, skipped=1, failed=0)
    assert (volume / "photo.jpg").read_bytes() == before
    (volume / "photo.jpg").write_bytes(before[:-1])
    errors = {}
    assert pii_media.convert("verify", known, errors=errors)["failed"] == 1
    assert errors == {"decrypt_error": 1}


def test_permission_error_blocks_startup(monkeypatch, volume):
    media.write("photo.jpg", jpeg(), field="media.feed_photo")
    def denied(*a, **kw):
        raise PermissionError("[TEST] private path must not be logged")
    monkeypatch.setattr(Path, "open", denied)
    errors = {}
    assert pii_media.convert("encrypt", {"photo.jpg": {"media.feed_photo"}}, startup=True,
                             errors=errors)["failed"] == 1
    assert errors == {"permission_error": 1}


def test_cli_database_failure_only_prints_counts(monkeypatch, capsys):
    def fail():
        raise RuntimeError("[TEST] secret database connection")
    monkeypatch.setattr(pii_media, "transaction", fail)
    assert pii_media.main(["encrypt"]) == 1
    result = capsys.readouterr()
    assert result.out == "converted=0 skipped=0 failed=1\n"
    assert "db_error=1" in result.err and "secret" not in result.err


@pytest.mark.parametrize("mounts,allowed", [("tmpfs\next4", False), ("ext4\ntmpfs", True)])
def test_overmount_uses_last_equal_depth_mount(monkeypatch, tmp_path, mounts, allowed):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    lines = "\n".join(f"{i} 0 0:0 / {tmp_path} rw - {kind} none rw" for i, kind in enumerate(mounts.splitlines()))
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: lines)
    if allowed:
        assert sensitive_temp.directory() == tmp_path
    else:
        with pytest.raises(RuntimeError, match="메모리"):
            sensitive_temp.directory()


def test_mock_restart_rewrites_fixture_with_new_ephemeral_key(tmp_path):
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, DATA_BACKEND="mock", MEDIA_DIR=str(tmp_path), APP_ENV="development",
               PYTHONPATH=str(root / "apps/api"), PII_KEYS="", PII_ACTIVE_KEY="", PII_INDEX_KEY="")
    script = '''from app.main import app
from app.mock import store
from app.core import media
assert app
for photo in store.state().feed_photos.values():
    assert media.read(photo['storage_path'], field='media.feed_photo').startswith(b'\\xff\\xd8\\xff')
'''
    for _ in range(2):
        result = subprocess.run([sys.executable, "-c", script], cwd=root, env=env,
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr


def test_real_upload_routes_spool_in_verified_directory(monkeypatch, tmp_path):
    from app.main import app
    from app import backend
    from app.core.auth import issue_token
    headers = {"Authorization": "Bearer " + issue_token(backend.users.get_user(seed.TEACHER))}
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    original = sensitive_upload.SpooledTemporaryFile
    handles = []
    def spool(**kwargs):
        assert kwargs["dir"] == tmp_path
        handle = original(**kwargs)
        handles.append(handle)
        return handle
    monkeypatch.setattr(sensitive_upload, "SpooledTemporaryFile", spool)
    routes = [(f"/classrooms/{seed.CLASS_STAR}/class-photos?taken_on=2026-11-30", "files"),
              (f"/classrooms/{seed.CLASS_STAR}/posts", "files"),
              (f"/consultations/{seed.demo_id('701')}/recordings", "file"), ("/documents", "file")]
    with TestClient(app) as client:
        for route, key in routes:
            count = len(handles)
            actor_headers = ({"Authorization": "Bearer " + issue_token(backend.users.get_user(seed.PARENT))}
                             if route.endswith("/posts") else headers)
            response = client.post("/api/v1" + route, headers=actor_headers, files={key: ("[TEST].bin", b"x" * (2 * 1024 * 1024))})
            assert response.status_code == 422, (route, response.status_code, response.text)
            assert len(handles) > count
    assert all(h.closed for h in handles)
    assert not list(tmp_path.iterdir())


def test_startup_reports_nonfatal_invalid_symlink_and_conflict(volume):
    volume.mkdir()
    (volume / "broken.jpg").write_bytes(b"[TEST] invalid photo")
    (volume / "conflict.jpg").write_bytes(jpeg())
    (volume / "link.jpg").symlink_to(volume / "broken.jpg")
    known = {"broken.jpg": {"media.feed_photo"}, "link.jpg": {"media.feed_photo"},
             "conflict.jpg": {"media.feed_photo", "media.class_photo"}}
    errors = {}
    assert pii_media.convert("encrypt", known, startup=True, errors=errors)["failed"] == 0
    assert errors == dict(invalid_format=1, conflict=1, symlink=1)
    assert (volume / "broken.jpg").read_bytes() == b"[TEST] invalid photo"


def test_route_preserves_cached_body_and_asgi_send():
    import asyncio
    from starlette.requests import Request
    async def endpoint(request: Request):
        assert await request.body() == b"[TEST] cached upload body"
        await request.send_push_promise("/[TEST]")
        return {"ok": True}
    sent = []
    async def receive():
        pytest.fail("[TEST] 이미 읽은 몸통을 다시 받으면 안 돼요")
    async def send(message):
        sent.append(message)
    scope = {"type": "http", "method": "POST", "path": "/", "headers": [],
             "query_string": b"", "extensions": {"http.response.push": {}}}
    request = Request(scope, receive, send)
    request._body = b"[TEST] cached upload body"
    route = sensitive_upload.SensitiveRoute("/", endpoint, methods=["POST"])
    async def invoke():
        from contextlib import AsyncExitStack
        async with AsyncExitStack() as stack:
            for key in ("fastapi_middleware_astack", "fastapi_inner_astack", "fastapi_function_astack"):
                scope[key] = stack
            await route.get_route_handler()(request)
    asyncio.run(invoke())
    assert sent == [{"type": "http.response.push", "path": "/[TEST]", "headers": []}]


def test_cli_empty_media_directory_is_nonblocking(monkeypatch, volume, capsys):
    from contextlib import contextmanager
    @contextmanager
    def connection():
        yield object()
    monkeypatch.setattr(pii_media, "transaction", connection)
    monkeypatch.setattr(pii_media, "references", lambda conn: {})
    assert pii_media.main(["encrypt"]) == 0
    result = capsys.readouterr()
    assert result.out == "converted=0 skipped=0 failed=0\n"
    assert "db_error=0" in result.err
    assert not volume.exists()
