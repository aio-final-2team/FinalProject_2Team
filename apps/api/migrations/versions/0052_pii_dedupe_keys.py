"""미등록 인계자 중복키의 원문을 키가 필요한 검색값으로 바꿔요."""

import json

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import blind_index, keyring

revision = "0052"
down_revision = "0051"
branch_labels = depends_on = None
# 작성 시점 SSOT. 나중 목록·업무 함수가 바뀌어도 이 이전은 그대로예요.
FIELD = "notifications.dedupe_key"
PREFIX = "unregistered_pickup:"


def _hash(source):
    return PREFIX + "h1:" + blind_index(source, field=FIELD, normalize=str)


def _convert(up):
    connection = op.get_bind()
    last = 0
    while True:
        rows = connection.execute(text("""SELECT id,org_id,request_id,dedupe_key FROM notifications
            WHERE id>:last AND dedupe_key LIKE :prefix ORDER BY id LIMIT 500 FOR UPDATE"""),
            {"last": last, "prefix": PREFIX + "%"}).mappings().all()
        if not rows:
            break
        for row in rows:
            source = row["dedupe_key"][len(PREFIX):]
            if up:
                # 옛 형식은 UUID:[이름,관계]. 잘못된 원문을 새 해시로 숨기지 않아요.
                rid, _, identity = source.partition(":")
                values = json.loads(identity)
                if rid != str(row["request_id"]) or not isinstance(values, list) or len(values) != 2:
                    raise RuntimeError("미등록 인계자 중복키의 원본 형식이 달라요")
                value = _hash(source)
            else:
                value = None
                snapshots = connection.scalars(text("""SELECT detail->'pickup_snapshot' FROM events
                    WHERE org_id=:org AND request_id=:request AND detail->>'unregistered_pickup'='true'
                    ORDER BY id"""), {"org": row["org_id"], "request": row["request_id"]})
                for snapshot in snapshots:
                    identity = json.dumps([snapshot.get("pickup_name"), snapshot.get("pickup_relation")],
                                          ensure_ascii=False, separators=(",", ":"))
                    candidate = f"{row['request_id']}:{identity}"
                    if _hash(candidate) == row["dedupe_key"]:
                        value = PREFIX + candidate
                        break
                if value is None:
                    raise RuntimeError("미등록 인계자 중복키의 원본 이력이 없어요")
            connection.execute(text("UPDATE notifications SET dedupe_key=:value WHERE id=:id"),
                               {"id": row["id"], "value": value})
        last = rows[-1]["id"]


def upgrade():
    keyring()
    _convert(True)


def downgrade():
    keyring()
    _convert(False)
