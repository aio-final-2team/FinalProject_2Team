"""[TEST] 본문을 읽기 전 거부한 업로드와 정상 응답 모두 측정한다."""

from app.core.constants import MAX_POST_BYTES
from app.mock import seed
from tests.integration.api.test_feed import CLASS, create, feed_backend as feed_backend

PRIVATE = "[TEST] 비공개 파일 이름"


def test_photo_upload_results(client, teacher, parent, feed_backend, caplog, seeded_db):
    from sqlalchemy import text

    caplog.set_level("INFO", logger="app")
    assert create(client, parent, tags=[[], []], body=PRIVATE).status_code == 201
    assert client.post(CLASS + "/posts", headers={**parent, "Content-Length": str(MAX_POST_BYTES + 1)}).status_code == 413
    assert client.post(CLASS + "/class-photos", params={"taken_on": "2026-11-30"}, headers=teacher,
                       files={"files": (PRIVATE, b"invalid", "image/jpeg")}).status_code == 422
    messages = [m for m in caplog.messages if "file_count_band=" in m]
    assert len(messages) == 3 and all("size_band=" in m for m in messages)
    assert "source=feed" in messages[0] and "result=ok" in messages[0]
    assert "file_count_band=unknown" in messages[1] and "result=413" in messages[1]
    assert "source=class" in messages[2] and "result=422" in messages[2]
    assert PRIVATE not in caplog.text
    if feed_backend == "db":
        with seeded_db.connect() as conn:
            detail = conn.scalar(text("SELECT detail FROM events WHERE org_id=:org AND action='feed_post_created' "
                                      "ORDER BY id DESC LIMIT 1"), dict(org=seed.ORG))
            assert PRIVATE not in str(detail)
            assert detail["similar_pairs"] == [{"distance_band": "0", "pairs": 1}]
            assert "split_pairs" not in detail
