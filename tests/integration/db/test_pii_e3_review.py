"""[TEST] 지연 작업의 현재 권한·동의와 500행 경계의 얼굴 이전을 확인해요."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID, uuid4

from alembic import command
import pytest
from sqlalchemy import text

from agents import consultations as analysis
from app import backend
from app.core import config, consultation_notes, field_crypto, media
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.mock import seed, store
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_class_photos import photo_env as photo_env, upload, listing
from tests.integration.db.test_pii_media import encrypted_env as encrypted_env, request_engine


def revoke(mode, who, reason):
    if mode == "mock":
        if reason == "inactive":
            user = store.state().users[who]
            store.state().users[who] = replace(user, is_active=False)
        elif reason in ("consent", "face"):
            item = "child_face" if reason == "face" else "ai_processing"
            store.state().consents.pop((seed.ORG, who, item, CONSENT_VERSION), None)
        else:
            store.state().classroom_staff = [row for row in store.state().classroom_staff if row.user_id != who]
    else:
        with transaction() as conn:
            if reason == "inactive":
                conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=who))
            elif reason in ("consent", "face"):
                conn.execute(text("DELETE FROM user_consents WHERE user_id=:id AND item=:item"),
                             dict(id=who, item="child_face" if reason == "face" else "ai_processing"))
            else:
                conn.execute(text("UPDATE classroom_staff SET valid_to=current_date-1 WHERE user_id=:id"), dict(id=who))


@pytest.mark.parametrize("who,reason", [(seed.TEACHER, "inactive"), (seed.TEACHER, "scope")])
def test_legacy_photo_denied_before_decryption(photo_env, monkeypatch, who, reason):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    repo = backend.class_photos
    run = repo.run
    monkeypatch.setattr(repo, "run", lambda _: None)
    response = upload(photo_env)
    assert response.status_code == 201, response.text
    pid = UUID(response.json()["items"][0]["id"])
    revoke(photo_env[0], who, reason)
    calls = []
    monkeypatch.setattr(media, "read", lambda *a, **kw: calls.append(a))
    run(pid)
    assert calls == []


@pytest.mark.parametrize("who,reason", [(seed.TEACHER, "consent"), (seed.PARENT, "consent"),
                                        (seed.PARENT, "face")])
def test_legacy_photo_reads_current_consent_before_decryption(photo_env, monkeypatch, who, reason):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    repo = backend.class_photos
    run = repo.run
    monkeypatch.setattr(repo, "run", lambda _: None)
    response = upload(photo_env)
    assert response.status_code == 201, response.text
    pid = UUID(response.json()["items"][0]["id"])
    revoke(photo_env[0], who, reason)
    events = []
    original_context, original_read = repo.context, media.read
    def context(*args):
        result = original_context(*args)
        events.append("consent")
        return result
    # DB의 consent는 ports.context를 통해 현재 동의 집합을 읽어요.
    if photo_env[0] == "db":
        from app.modules.photos import ports
        monkeypatch.setattr(ports, "context", context)
    else:
        monkeypatch.setattr(repo, "context", context)
    def read(*args, **kwargs):
        assert events and events[0] == "consent"
        events.append("decrypt")
        return original_read(*args, **kwargs)
    monkeypatch.setattr(media, "read", read)
    run(pid)
    assert "decrypt" in events
    photo = next(p for p in listing(photo_env)["items"] if p["id"] == str(pid))
    assert photo["status"] in ("ready", "blurry")
    assert photo["faces"]
    if reason == "face":
        assert all(f["child_id"] != str(seed.CHILD) and
                   all(c["child_id"] != str(seed.CHILD) for c in f["candidates"]) for f in photo["faces"])


@pytest.mark.parametrize("who,reason", [(seed.TEACHER, "inactive"), (seed.TEACHER, "consent"),
                                        (seed.PARENT, "consent")])
def test_legacy_audio_denied_before_decryption(encrypted_env, monkeypatch, who, reason):
    if config.settings.agent_design != "legacy":
        pytest.skip("[TEST] A는 기존 감독 권한 경로에서 검사해요")
    ctx = encrypted_env
    engine = None if ctx.mode == "mock" else request_engine()
    bid, _ = booking(SimpleNamespace(engine=engine))
    teacher = backend.users.get_user(seed.TEACHER)
    note = consultation_notes.upload(teacher, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    revoke(ctx.mode, who, reason)
    calls = []
    monkeypatch.setattr(media, "read", lambda *a, **kw: calls.append(a))
    with pytest.raises((PermissionError, ApiError)):
        consultation_notes.run(note["id"])
    assert calls == []


def test_face_migration_crosses_500_rows_and_rotates_with_real_tool(seeded_db, alembic_config):
    from app.core.class_photos import pack
    from app.maintenance.pii_rotate import rotate_database
    import numpy as np
    command.downgrade(alembic_config, "0052")
    raw = pack(np.eye(512)[0])
    ids = [uuid4() for _ in range(501)]
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO face_gallery(id,org_id,child_id,embedding,source)
            VALUES (:id,:org,:child,:value,'confirmed')"""),
            [dict(id=key, org=seed.ORG, child=seed.CHILD, value=raw) for key in ids])
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as conn:
        assert rotate_database(conn)["rotated"] >= 501
        values = list(conn.scalars(text("SELECT embedding FROM face_gallery WHERE id=ANY(:ids)"), {"ids": ids}))
        assert len(values) == 501
        assert all(field_crypto.decrypt_bytes(bytes(v), field="face_gallery.embedding") == raw for v in values)
    command.downgrade(alembic_config, "0052")
    with seeded_db.connect() as conn:
        assert all(bytes(v) == raw for v in conn.scalars(text("SELECT embedding FROM face_gallery WHERE id=ANY(:ids)"), {"ids": ids}))


def test_legacy_audio_still_analyzes_with_current_permission(encrypted_env):
    if config.settings.agent_design != "legacy":
        pytest.skip("[TEST] A는 기존 감독 경로를 써요")
    ctx = encrypted_env
    engine = None if ctx.mode == "mock" else request_engine()
    bid, _ = booking(SimpleNamespace(engine=engine))
    teacher = backend.users.get_user(seed.TEACHER)
    note = consultation_notes.upload(teacher, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    consultation_notes.run(note["id"])
    assert consultation_notes.detail(teacher, bid)["status"] == "draft"
