"""옛 API를 켜 둔 채 새 판을 올려도 되는지 봐요. 되면 0, 안 되면 1로 끝나요. 배포할 때 새 이미지로 돌려요(infra/team-server/deploy.sh).

아직 안 올린 마이그레이션이 없으면 돼요. 있으면 파일마다 `OLD_CODE_OK = True`가 적혀 있어야 해요.
열이나 표를 더하기만 해서 옛 코드가 그대로 도는 것을 확인한 마이그레이션에만 적어요. 지우거나 이름을 바꾸면 적지 않아요.
"""
import sys

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.db import get_engine


def blocking(script, current):
    """옛 API를 먼저 멈춰야 하는 마이그레이션 번호."""
    return [step.revision for step in script.iterate_revisions("head", current) if not getattr(step.module, "OLD_CODE_OK", False)]


if __name__ == "__main__":
    with get_engine().connect() as connection:
        now = MigrationContext.configure(connection).get_current_revision()
    blocked = blocking(ScriptDirectory.from_config(Config("apps/api/alembic.ini")), now)
    print(f"API를 멈추고 올릴 마이그레이션: {', '.join(blocked)}" if blocked else "API를 하나씩 바꿔요")
    sys.exit(bool(blocked))
