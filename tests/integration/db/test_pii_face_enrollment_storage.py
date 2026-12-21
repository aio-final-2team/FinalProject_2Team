"""[TEST] 얼굴 등록 뒤 DB에는 암호문만 남고 같은 벡터를 비교해요."""

import numpy as np

from app.core.class_photos import open_embedding
from app.core.field_crypto import FILE_MAGIC
from tests.integration.db.test_mt_face_enrollment import (
    client as client, enrolled, gallery, status, upload,
)


def test_enrollment_stores_encrypted_vectors_and_preserves_retry(client):
    assert upload(client).status_code == 202
    assert status(client)["status"] == "ready"
    vectors = enrolled()
    assert len(vectors) == 5
    for row in gallery():
        blob = bytes(row.embedding)
        assert blob.startswith(FILE_MAGIC) and len(blob) > 2048
        plain = open_embedding(blob, table="face_gallery")
        assert len(plain) == 2048
        assert plain not in blob
    assert upload(client).status_code == 202
    assert status(client)["status"] == "ready"
    assert all(any(np.allclose(before, after) for after in enrolled().values())
               for before in vectors.values())
