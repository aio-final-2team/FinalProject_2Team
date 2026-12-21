"""[TEST] 얼굴 원본 직렬화·비교·캐시를 유지하고 컬럼마다 암호화해요."""

import base64
from uuid import uuid4

from cryptography.exceptions import InvalidTag
import numpy as np
import pytest

from agents.photos import org_model
from agents.photos.decide import decide
from agents.photos.faces import Face
from app.core import class_photos as rules, field_crypto as crypto
from app.core.pii_fields import FIELDS

FACE_FIELDS = tuple(item for item in FIELDS if item.kind == "bytes" and item.table in {"class_photo_faces", "face_gallery"})


@pytest.fixture(autouse=True)
def keys():
    crypto.reset_keyring()
    yield
    crypto.reset_keyring()


@pytest.mark.parametrize("item", FACE_FIELDS, ids=lambda item: item.name)
def test_face_columns_roundtrip_reject_plaintext_and_other_aad(item):
    raw = rules.pack(np.eye(512)[0])
    sealed = rules.seal_embedding(raw, table=item.table)
    assert sealed.startswith(crypto.FILE_MAGIC) and len(sealed) != 2048 and sealed != raw
    assert rules.open_embedding(sealed, table=item.table) == raw
    assert np.array_equal(rules.unpack(rules.open_embedding(sealed, table=item.table)), np.eye(512)[0])
    assert rules.open_embedding(None, table=item.table) is None
    assert rules.seal_embedding(None, table=item.table) is None
    with pytest.raises(ValueError):
        rules.open_embedding(raw, table=item.table)
    other = next(field for field in FACE_FIELDS if field != item)
    with pytest.raises(InvalidTag):
        rules.open_embedding(sealed, table=other.table)
    with pytest.raises(InvalidTag):
        rules.open_embedding(sealed[:-1] + bytes([sealed[-1] ^ 1]), table=item.table)
    with pytest.raises(ValueError):
        rules.seal_embedding(b"[TEST] short", table=item.table)
    with pytest.raises(ValueError):
        rules.open_embedding(crypto.encrypt_bytes(b"short", field=item.name), table=item.table)


@pytest.mark.parametrize("kid", ["n", "next-key.2", "k" * 64])
def test_each_bytes_field_rotates_and_reads_without_old_key(monkeypatch, kid):
    raw = rules.pack(np.eye(512)[1])
    sealed = {item.name: crypto.encrypt_bytes(raw, field=item.name) for item in FACE_FIELDS}
    ring = crypto.keyring()
    old = base64.b64encode(ring.keys[ring.active]).decode()
    new = base64.b64encode(b"C" * 32).decode()
    monkeypatch.setenv("PII_KEYS", f"{ring.active}:{old},{kid}:{new}")
    monkeypatch.setenv("PII_ACTIVE_KEY", kid)
    crypto.reset_keyring()
    rotated = {name: crypto.encrypt_bytes(crypto.decrypt_bytes(value, field=name), field=name)
               for name, value in sealed.items()}
    monkeypatch.setenv("PII_KEYS", f"{kid}:{new}")
    crypto.reset_keyring()
    for item in FACE_FIELDS:
        assert len(rotated[item.name]) == 2081 + len(kid.encode())
        assert rules.open_embedding(rotated[item.name], table=item.table) == raw
        with pytest.raises(KeyError):
            rules.open_embedding(sealed[item.name], table=item.table)


def test_comparison_probabilities_cosine_and_cache_survive_ciphertext_rotation():
    org, children = uuid4(), [uuid4(), uuid4()]
    photo = dict(id=uuid4(), org_id=org, classroom_id=None)
    vectors = np.eye(512)[:2]
    gallery = {child: [vectors[index], vectors[index]] for index, child in enumerate(children)}
    rows = [dict(child_id=child, embedding=rules.seal_embedding(rules.pack(vector), table="face_gallery"))
            for child, values in gallery.items() for vector in values]
    found = [Face([0, 0, 1, 1], .99, vectors[0]), Face([2, 2, 3, 3], .98, np.eye(512)[9])]
    expected = decide(found, org, gallery, children, set(children))
    _, actual = rules.analyze(photo, None, rows, {child: {} for child in children}, set(children), detected=(123., found))
    assert [{key: row[key] for key in ("decision", "child_id", "candidates")} for row in actual] == [
        {**{key: row[key] for key in ("decision", "child_id")},
         "candidates": [{**candidate, "child_id": str(candidate["child_id"])} for candidate in row["candidates"]]}
        for row in expected]
    model = org_model.get_model(org, gallery)
    for row in rows:
        row["embedding"] = rules.seal_embedding(rules.open_embedding(row["embedding"], table="face_gallery"), table="face_gallery")
    rules.analyze(photo, None, rows, {child: {} for child in children}, set(children), detected=(123., found))
    assert org_model.get_model(org, gallery) is model
    assert model.probabilities(vectors[0]) == org_model.get_model(org, gallery).probabilities(vectors[0])
    assert float(rules.unpack(rules.open_embedding(rows[0]["embedding"], table="face_gallery")) @ vectors[0]) == 1.
    org_model.forget(org)


def test_missing_keys_never_store_a_face(monkeypatch):
    monkeypatch.setattr(crypto, "_ephemeral", False)
    for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
        monkeypatch.delenv(name, raising=False)
    crypto.reset_keyring()
    with pytest.raises(RuntimeError):
        rules.stored_face(dict(embedding=bytes(2048)))


def test_database_json_verification_does_not_encrypt_again(monkeypatch):
    from app.core import pii_fields
    from app.maintenance.pii_rotate import _rotate

    spec = pii_fields.PiiField("sample", "payload", "json", json_keys=("*",))
    sealed = pii_fields.encode_value({"summary": "[TEST] 읽기 전용 검증"}, spec)
    def no_encrypt(*args, **kwargs):
        pytest.fail("[TEST] 읽기 전용 검증에서 새 암호문을 만들면 안 돼요")
    monkeypatch.setattr(crypto, "encrypt", no_encrypt)
    monkeypatch.setattr(pii_fields, "encrypt", no_encrypt)
    assert _rotate(sealed, spec, verify=True) is None
