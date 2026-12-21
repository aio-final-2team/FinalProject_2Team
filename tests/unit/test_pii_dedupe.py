"""미등록 인계자 키는 원문 없이 원래의 정확한 중복 기준을 보존해요."""

from uuid import uuid4

from app.core.care import unregistered_pickup_key
from app.core.pii_fields import index_value, read_row, write_row


def test_dedupe_identity_is_exact_and_request_scoped():
    rid = uuid4()
    identity = {"pickup_name": "[TEST] Name", "pickup_relation": "이모"}
    key = unregistered_pickup_key(rid, identity)
    assert key.startswith("unregistered_pickup:h1:") and len(key.rsplit(":", 1)[1]) == 64
    assert str(rid) not in key and identity["pickup_name"] not in key and "이모" not in key
    assert unregistered_pickup_key(str(rid), {**identity, "pickup_time": "17:00"}) == key
    for other_rid, changes in [(uuid4(), {}), (rid, {"pickup_name": "[TEST] name"}),
                               (rid, {"pickup_name": "[TEST] Name "}), (rid, {"pickup_relation": "고모"})]:
        assert unregistered_pickup_key(other_rid, identity | changes) != key
    assert index_value(" A ", "notifications.dedupe_key") != index_value("a", "notifications.dedupe_key")


def test_generic_storage_helpers_preserve_one_way_keys():
    row = {"dedupe_key": unregistered_pickup_key(uuid4(), {}), "body": "[TEST]"}
    stored = write_row(row, "notifications")
    assert read_row(stored, "notifications") == row
    assert stored["dedupe_key"] == row["dedupe_key"]
