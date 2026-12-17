"""[TEST] 얼굴 저장·갤러리 AAD·0057 전수 왕복·실패 원자성을 검사해요."""

import base64
from dataclasses import replace
from uuid import UUID, uuid4

from alembic import command
from cryptography.exceptions import InvalidTag
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import backend
from app.core import class_photos as rules, config, field_crypto as crypto
from app.core.db import transaction
from app.core.pii_fields import FIELDS
from app.mock import seed, store
from app.modules.photos import ports
from tests.integration.db.test_class_photos import (
    VECTORS, assign, created, gallery, photo_env as photo_env,
)

BYTE_FIELDS = tuple(item for item in FIELDS if item.kind == "bytes")


@pytest.fixture(autouse=True)
def fresh_keys():
    crypto.reset_keyring()
    yield
    crypto.reset_keyring()


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_face_assignment_reencrypts_gallery_and_preserves_next_comparison(photo_env, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    photo = created(photo_env)
    face_id = UUID(photo["faces"][0]["id"])
    assert photo["faces"][0]["child_id"] == str(seed.CHILD)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    if photo_env[0] == "mock":
        face = store.state().class_photo_faces[face_id]["embedding"]
    else:
        with transaction() as connection:
            face = connection.scalar(text("SELECT embedding FROM class_photo_faces WHERE id=:id"), dict(id=face_id))
    learned, = [row["embedding"] for row in gallery(photo_env) if row["source_face_id"] == face_id]
    assert bytes(face) != bytes(learned)
    assert rules.open_embedding(face, table="class_photo_faces") == rules.pack(VECTORS[0])
    assert rules.open_embedding(learned, table="face_gallery") == rules.pack(VECTORS[0])
    with pytest.raises(InvalidTag):
        rules.open_embedding(face, table="face_gallery")
    assert created(photo_env)["faces"][0]["child_id"] == str(seed.CHILD)
    if photo_env[0] == "db":
        with transaction() as connection:
            for item in BYTE_FIELDS:
                values = list(connection.scalars(text(f'SELECT "{item.column}" FROM "{item.table}" WHERE "{item.column}" IS NOT NULL')))
                assert values and all(bytes(value).startswith(crypto.FILE_MAGIC) and len(value) != 2048 for value in values)
    assert assign(photo_env, photo, None).status_code == 200
    assert not [row for row in gallery(photo_env) if row["source_face_id"] == face_id]


def snapshot(engine):
    with engine.connect() as connection:
        return {item.name: [(row.id, None if row.embedding is None else bytes(row.embedding)) for row in connection.execute(
            text(f'SELECT id,"{item.column}" FROM "{item.table}" ORDER BY id'))] for item in BYTE_FIELDS}


def test_existing_faces_upgrade_downgrade_and_plaintext_rejected(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0037")
    face, empty = uuid4(), uuid4()
    raw = rules.pack(VECTORS[0])
    with seeded_db.begin() as connection:
        for fid, value, child in ((face, raw, seed.CHILD), (empty, None, None)):
            connection.execute(text("""INSERT INTO class_photo_faces(id,org_id,feed_photo_id,box,det,embedding,decision,child_id)
                VALUES (:id,:org,:photo,'[0,0,1,1]',1,:embedding,:decision,:child)"""),
                dict(id=fid, org=seed.ORG, photo=seed.demo_id("f02"), embedding=value, child=child,
                     decision="auto" if child else "unknown"))
    original = snapshot(seeded_db)
    for _ in range(2):
        command.upgrade(alembic_config, "head")
        encrypted = snapshot(seeded_db)
        for item in BYTE_FIELDS:
            assert [(fid, rules.open_embedding(value, table=item.table)) for fid, value in encrypted[item.name]] == original[item.name]
        with seeded_db.begin() as connection:
            for value in (raw, b"YCE1", b"X" * 2085, b"YCE1\x00" + b"X" * 2080):
                with pytest.raises(IntegrityError), connection.begin_nested():
                    connection.execute(text("UPDATE class_photo_faces SET embedding=:value WHERE id=:id"), dict(id=face, value=value))
        command.downgrade(alembic_config, "0037")
        assert snapshot(seeded_db) == original
    command.upgrade(alembic_config, "head")


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("missing", ["PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"])
@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
def test_missing_keys_fail_without_changing_rows_or_revision(seeded_db, alembic_config, monkeypatch, missing, direction, empty):
    if empty:
        with seeded_db.begin() as connection:
            connection.execute(text("TRUNCATE organizations CASCADE"))
    if direction == "upgrade":
        command.downgrade(alembic_config, "0037")
    original = snapshot(seeded_db)
    with monkeypatch.context() as patch:
        patch.delenv(missing)
        crypto.reset_keyring()
        with pytest.raises(RuntimeError):
            if direction == "upgrade":
                command.upgrade(alembic_config, "head")
            else:
                command.downgrade(alembic_config, "0037")
        assert snapshot(seeded_db) == original
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == ("0037" if direction == "upgrade" else "0057")
    crypto.reset_keyring()
    command.upgrade(alembic_config, "head")


def test_tampered_gallery_downgrade_rolls_back_all_prior_rows(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO class_photo_faces(org_id,feed_photo_id,child_id,box,det,embedding,decision)
            VALUES (:org,:photo,:child,'[0,0,1,1]',1,:value,'auto')"""),
            dict(org=seed.ORG, photo=seed.demo_id("f02"), child=seed.CHILD,
                 value=rules.seal_embedding(rules.pack(VECTORS[0]), table="class_photo_faces")))
        fid, value = connection.execute(text("SELECT id,embedding FROM face_gallery ORDER BY id LIMIT 1")).one()
        original = bytes(value)
        broken = original[:-1] + bytes([original[-1] ^ 1])
        connection.execute(text("UPDATE face_gallery SET embedding=:value WHERE id=:id"), dict(id=fid, value=broken))
    before = snapshot(seeded_db)
    with pytest.raises(InvalidTag):
        command.downgrade(alembic_config, "0037")
    assert snapshot(seeded_db) == before
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE face_gallery SET embedding=:value WHERE id=:id"), dict(id=fid, value=original))


@pytest.mark.parametrize("kid", ["n", "회전", "k" * 255])
def test_ssot_bytes_rotate_in_database_with_variable_key_id(seeded_db, monkeypatch, kid):
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO class_photo_faces(org_id,feed_photo_id,child_id,box,det,embedding,decision)
            VALUES (:org,:photo,:child,'[0,0,1,1]',1,:value,'auto')"""),
            dict(org=seed.ORG, photo=seed.demo_id("f02"), child=seed.CHILD,
                 value=rules.seal_embedding(rules.pack(VECTORS[0]), table="class_photo_faces")))
    before = snapshot(seeded_db)
    expected = {item.name: [(fid, rules.open_embedding(value, table=item.table)) for fid, value in before[item.name]]
                for item in BYTE_FIELDS}
    ring = crypto.keyring()
    old = base64.b64encode(ring.keys[ring.active]).decode()
    new = base64.b64encode(b"C" * 32).decode()
    monkeypatch.setenv("PII_KEYS", f"{ring.active}:{old},{kid}:{new}")
    monkeypatch.setenv("PII_ACTIVE_KEY", kid)
    crypto.reset_keyring()
    with seeded_db.begin() as connection:
        for item in BYTE_FIELDS:
            for fid, value in before[item.name]:
                if value is not None:
                    output = crypto.encrypt_bytes(crypto.decrypt_bytes(value, field=item.name), field=item.name)
                    connection.execute(text(f'UPDATE "{item.table}" SET "{item.column}"=:value WHERE id=:id'),
                                       dict(id=fid, value=output))
    monkeypatch.setenv("PII_KEYS", f"{kid}:{new}")
    crypto.reset_keyring()
    after = snapshot(seeded_db)
    for item in BYTE_FIELDS:
        assert [(fid, rules.open_embedding(value, table=item.table)) for fid, value in after[item.name]] == expected[item.name]
        for _, value in after[item.name]:
            if value is not None:
                assert len(value) == 2081 + len(kid.encode())
                assert len(crypto.decrypt_bytes(value, field=item.name)) == 2048



def test_a_photo_port_encrypts_analysis_and_keeps_unknown_null(photo_env, monkeypatch):
    if photo_env[0] == "mock":
        pytest.skip("[TEST] A 저장 창구는 DB에서 검사해요")
    from agents.photos.faces import Face
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(backend.class_photos, "run", lambda _: None)
    photo = created(photo_env)
    pid = UUID(photo["id"])
    with transaction() as connection:
        children, consented, _ = ports.consent(connection, seed.ORG)
        saved = connection.execute(text("SELECT * FROM class_photos WHERE id=:id"), dict(id=pid)).mappings().one()
        gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"), dict(org=seed.ORG)).mappings().all()
        score, faces = rules.analyze(saved, None, gallery, children, consented, detected=(150., [
            Face([0, 0, 1, 1], .99, VECTORS[0]), Face([2, 2, 3, 3], .99, VECTORS[9])]))
        ports.save_analysis(connection, seed.ORG, pid, score, faces)
        rows = connection.execute(text("SELECT child_id,embedding FROM class_photo_faces WHERE photo_id=:id"), dict(id=pid)).all()
        assert len(rows) == 2
        for child, value in rows:
            if child is None:
                assert value is None
            else:
                assert rules.open_embedding(value, table="class_photo_faces") == rules.pack(VECTORS[0])
