"""[TEST] 얼굴 등록은 develop의 퇴소 시각 이전 뒤에 한 사슬로 이어져요."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_face_enrollment_follows_develop_head():
    root = Path(__file__).resolve().parents[2]
    scripts = ScriptDirectory.from_config(Config(str(root / "apps/api/alembic.ini")))
    assert scripts.get_revision("0049").down_revision == "0035"
    assert scripts.get_heads() == ["0049"]
    assert [rev.revision for rev in scripts.walk_revisions("0033", "0049")] == ["0049", "0035", "0034", "0033"]
