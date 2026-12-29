"""[TEST] 같은 파일이 반 사진과 소식에 모두 올라가도 앨범에서 한 번만 보이게 하는 값을 확인해요."""

from datetime import date, datetime
from uuid import uuid4

from app.core import class_photos, feed

ORG, SHA = uuid4(), "a" * 64


def keys(org=ORG, sha=SHA):
    row = dict(id=uuid4(), org_id=org, media_type="image/jpeg", size_bytes=1, sha256=sha, blur_score=None)
    sent = class_photos.photo_view({**row, "classroom_id": uuid4(), "taken_on": date.today(), "status": "published"}, parent=True)
    posted = feed.photo_view({**row, "post_id": uuid4(), "created_at": datetime.now()})
    return sent["same_file_key"], posted["same_file_key"]


def test_the_same_file_has_one_key_in_class_photos_and_feed():
    sent, posted = keys()
    assert sent == posted and sent not in SHA
    assert keys(sha="b" * 64)[0] != sent
    assert keys(sha=None) == (None, None)


def test_another_kindergarten_never_shares_the_key():
    assert keys(org=uuid4())[0] != keys()[0]
