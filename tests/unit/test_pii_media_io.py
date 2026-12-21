"""[TEST] 미디어 암호화·회전·중단 정리. 외부 호출이나 업무 DB 없이 검사해요."""

import base64
import asyncio
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from PIL import Image
import pytest

from app import backend
from app.core import field_crypto as crypto, growth_videos, media
from app.core.pii_fields import MEDIA_FIELDS
from app.maintenance import pii_media


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path / "media")))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setenv("TMPDIR", str(scratch))
    crypto.reset_keyring()
    yield scratch
    crypto.reset_keyring()


def jpeg():
    output = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(output, "JPEG")
    return output.getvalue()


def sample(field):
    if "photo" in field:
        return jpeg()
    if field == "media.consultation_audio":
        return b"RIFF\x00\x00\x00\x00WAVE[TEST]"
    return b"\x00\x00\x00\x18ftypisom[TEST]"


@pytest.mark.parametrize("item", MEDIA_FIELDS, ids=lambda item: item.field)
def test_every_kind_is_encrypted_and_bound_to_its_aad(item):
    raw = sample(item.field)
    name = media.save(raw, {"extension": "bin"}, field=item.field)
    stored = media.path(name).read_bytes()
    assert stored.startswith(crypto.FILE_MAGIC) and not stored.startswith((b"\xff\xd8\xff", b"RIFF"))
    assert stored[4:8] != b"ftyp" and stored != raw
    assert media.read(name, field=item.field) == raw
    with pytest.raises(InvalidTag):
        media.read(name, field="media.wrong")


def test_plaintext_and_symlinks_fail_closed(tmp_path):
    media.path("").mkdir()
    media.path("plain.jpg").write_bytes(jpeg())
    with pytest.raises(ValueError):
        media.read("plain.jpg", field="media.feed_photo")
    for name in ("../private", "/private"):
        with pytest.raises(ValueError):
            media.path(name)
    outside = tmp_path / "outside"
    outside.mkdir()
    (media.path("") / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        media.write("link/plain.jpg", jpeg(), field="media.feed_photo")
    assert not list(outside.iterdir())


def test_atomic_write_keeps_old_file_and_cleans_temporary_on_failure(monkeypatch):
    media.write("photo.jpg", jpeg(), field="media.feed_photo")
    before = media.path("photo.jpg").read_bytes()
    def fail(*args):
        raise OSError("[TEST] replace failed")
    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        media.write("photo.jpg", b"[TEST] new", field="media.feed_photo")
    assert media.path("photo.jpg").read_bytes() == before
    assert sorted(p.name for p in media.path("").iterdir()) == ["photo.jpg"]


@pytest.mark.parametrize("item", MEDIA_FIELDS, ids=lambda item: item.field)
def test_converter_encrypt_rerun_rotate_old_key_removal_and_decrypt(monkeypatch, item):
    raw = sample(item.field)
    media.path("").mkdir()
    media.path("photo.jpg").write_bytes(raw)
    known = {"photo.jpg": {item.field}}
    assert pii_media.convert("encrypt", known) == dict(converted=1, skipped=0, failed=0)
    assert pii_media.convert("encrypt", known) == dict(converted=0, skipped=1, failed=0)
    before = media.path("photo.jpg").read_bytes()
    old = crypto.keyring()
    new_key = base64.b64encode(b"C" * 32).decode()
    monkeypatch.setenv("PII_KEYS", f"{old.active}:" + base64.b64encode(old.keys[old.active]).decode() + f",next:{new_key}")
    monkeypatch.setenv("PII_ACTIVE_KEY", "next")
    crypto.reset_keyring()
    assert pii_media.convert("rotate", known) == dict(converted=1, skipped=0, failed=0)
    monkeypatch.setenv("PII_KEYS", f"next:{new_key}")
    crypto.reset_keyring()
    assert media.read("photo.jpg", field=item.field) == raw
    assert media.path("photo.jpg").read_bytes() != before
    assert pii_media.convert("decrypt", known) == dict(converted=1, skipped=0, failed=0)
    assert media.path("photo.jpg").read_bytes() == raw
    assert pii_media.convert("decrypt", known) == dict(converted=0, skipped=1, failed=0)


def test_converter_preserves_unknown_conflict_missing_broken_and_escape(tmp_path):
    root = media.path("")
    root.mkdir()
    for name in ("unknown.jpg", "conflict.jpg", "broken.jpg", "wrong-aad.jpg"):
        (root / name).write_bytes(jpeg())
    media.write("broken.jpg", jpeg(), field="media.feed_photo")
    (root / "broken.jpg").write_bytes((root / "broken.jpg").read_bytes()[:-1])
    media.write("wrong-aad.jpg", jpeg(), field="media.class_photo")
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(jpeg())
    (root / "link.jpg").symlink_to(outside)
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    known = {"conflict.jpg": {"media.class_photo", "media.feed_photo"},
             "broken.jpg": {"media.feed_photo"}, "wrong-aad.jpg": {"media.feed_photo"},
             "link.jpg": {"media.feed_photo"}, "missing.jpg": {"media.feed_photo"},
             "../outside.jpg": {"media.feed_photo"}}
    assert pii_media.convert("encrypt", known) == dict(converted=0, skipped=0, failed=7)
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    assert outside.read_bytes() == jpeg()


def test_missing_keys_fail_even_when_empty_and_cli_prints_only_counts(monkeypatch, capsys):
    monkeypatch.setattr(crypto, "_ephemeral", False)
    for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
        monkeypatch.delenv(name, raising=False)
    crypto.reset_keyring()
    with pytest.raises(RuntimeError):
        pii_media.convert("encrypt", {})
    assert pii_media.main(["encrypt"]) == 1
    assert capsys.readouterr().out == "converted=0 skipped=0 failed=1\n"
    with pytest.raises(RuntimeError):
        media.write("private.jpg", jpeg(), field="media.feed_photo")
    assert not media.path("private.jpg").exists()


@pytest.mark.parametrize("kind", ["photo", "profile"])
@pytest.mark.parametrize("fail", [False, True])
def test_download_stream_keeps_plain_length_and_closes_on_disconnect(kind, fail):
    from app.api.routes.feed import OpenPhotoResponse
    from app.api.routes.photos import OpenFileResponse
    raw, sent = jpeg(), []
    handle = BytesIO(raw)
    response = OpenPhotoResponse(handle, {"media_type": "image/jpeg"}) if kind == "photo" else OpenFileResponse(handle, "image/jpeg")
    async def receive():
        return {"type": "http.disconnect"}
    async def send(message):
        if fail:
            raise RuntimeError("[TEST] client disconnected")
        sent.append(message)
    call = response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
    if fail:
        with pytest.raises(RuntimeError):
            asyncio.run(call)
    else:
        asyncio.run(call)
        headers = dict(sent[0]["headers"])
        assert int(headers[b"content-length"]) == len(raw)
        assert b"".join(m.get("body", b"") for m in sent[1:]) == raw
    assert handle.closed


@pytest.mark.parametrize("failure", [None, "encode", "save", "expired"])
def test_video_uses_decrypted_temporary_inputs_and_always_cleans(monkeypatch, isolated, failure):
    media.write("input.jpg", jpeg(), field="media.feed_photo")
    row = {"id": uuid4(), "status": "queued"}
    saves = []
    def save(value):
        if failure == "save" and value["status"] == "done":
            raise OSError("[TEST] database unavailable")
        saves.append(value.copy())
    @contextmanager
    def locked(_):
        yield SimpleNamespace(save=save), row
    monkeypatch.setattr(growth_videos, "locked", locked)
    monkeypatch.setattr(growth_videos, "refresh", lambda *args: None)
    monkeypatch.setattr(growth_videos, "sources", lambda *args: [media.path("input.jpg")])
    monkeypatch.setattr(backend, "growth_videos", SimpleNamespace(__name__="app.modules.feed.growth_videos"))
    def encode(paths, output):
        assert all(p.is_relative_to(isolated) and p.read_bytes() == jpeg() for p in paths)
        output.write_bytes(b"\x00\x00\x00\x18ftypisom[TEST]")
        if failure == "encode":
            raise TimeoutError("[TEST] encoder timed out")
        if failure == "expired":
            row["status"] = "expired"
    monkeypatch.setattr(growth_videos, "encode", encode)
    growth_videos.run(row["id"])
    assert not list(isolated.iterdir())
    outputs = list(media.path("").rglob("*.mp4"))
    assert len(outputs) == int(failure is None)
    if failure is None:
        assert row["status"] == "done" and row["size_bytes"] == 18
        assert media.read(row["storage_path"], field="media.growth_video") == b"\x00\x00\x00\x18ftypisom[TEST]"
    else:
        assert not outputs


@pytest.mark.parametrize("fail", [False, True])
def test_audio_transcription_gets_plain_bytes_and_cleans_on_sdk_failure(monkeypatch, isolated, fail):
    from datetime import datetime
    from app.core import consultation_notes as notes
    from app.core.schedule import KST
    raw = b"RIFF\x00\x00\x00\x00WAVE[TEST]"
    name = media.save(raw, {"extension": "wav"}, field="media.consultation_audio")
    seen = []
    def transcribe(path, *, stub):
        assert path.is_relative_to(isolated) and path.suffix == ".wav" and path.read_bytes() == raw
        seen.append(path)
        if fail:
            raise ConnectionError("[TEST] SDK failure")
        return "[TEST] 가상 상담"
    monkeypatch.setattr(notes.analysis, "transcribe", transcribe)
    monkeypatch.setattr(notes.analysis, "summarize", lambda *args, **kw: dict(
        summary="[TEST] 상담", parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None))
    note = dict(id=uuid4(), audio_path=name, created_at=datetime.now(KST))
    if fail:
        with pytest.raises(ConnectionError):
            notes.analyze(note)
    else:
        assert notes.analyze(note)["ai_original"]["transcript"] == "[TEST] 가상 상담"
    assert seen and not seen[0].exists() and not list(isolated.iterdir())
    assert media.read(name, field="media.consultation_audio") == raw
