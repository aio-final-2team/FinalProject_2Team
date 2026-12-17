"""[TEST] 검토 이력 판은 지정 번호와 이전 판의 허용 목록을 이어받는다."""

from importlib import import_module


def test_review_actions_extend_previous_revision():
    migration = import_module("apps.api.migrations.versions.0047_review_events")
    previous = import_module(f"apps.api.migrations.versions.{migration.down_revision}_service_logs")
    fallback = import_module("apps.api.migrations.versions.0035_child_withdrawn_at")
    expected = getattr(previous, "ACTIONS", f"{fallback.PREVIOUS_ACTIONS},'{fallback.NEW_ACTION}'")
    assert migration.revision == "0047" and migration.down_revision == "0039"
    assert migration.PREVIOUS_ACTIONS == expected
    assert migration.ACTIONS == f"{expected},{migration.NEW_ACTIONS}"
