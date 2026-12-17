"""가상 돌봄 메모만 채워요. 분류는 자료에서 그대로 읽고 일반 메모에는 넣지 않아요."""
import json
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed
from db.seeds.pii import seed_text


def seed_care_notes(connection, convert=lambda value: value):
    org = convert(seed.ORG)
    rows = json.loads((seed.fixtures_dir() / "memories/care_notes.json").read_text(encoding="utf-8"))
    # 삭제·거절 시 본문까지 지워지므로 기존 쌍에는 메모를 새로 만들지 않아요.
    present = set(connection.execute(text("""
        SELECT owner_id,child_id FROM memories WHERE org_id=:org AND kind='care_note'
    """), {"org": org}).tuples())
    for row in rows:
        owner, child = (convert(UUID(row[key])) for key in ("owner_id", "child_id"))
        data = {"is_virtual": True}
        if "category" in row:
            data["category"] = row["category"]
        args = {**row, "org": org, "owner_id": owner, "child_id": child, "data": json.dumps(data)}
        if (owner, child) in present:
            if "category" in row:
                candidates = connection.execute(seed_text(connection, """
                    SELECT id,content,structured FROM memories
                    WHERE org_id=:org AND owner_id=:owner_id AND child_id=:child_id AND kind='care_note'
                      AND deleted_at IS NULL AND confirm_status<>'discarded'
                    FOR UPDATE
                """, reads=('memories.content', 'memories.structured')), args).mappings()
                for item in candidates:
                    if (item['content'] == row['content'] and item['structured'].get('is_virtual') is True
                            and not str(item['structured'].get('category') or '').strip()):
                        connection.execute(seed_text(connection, "UPDATE memories SET structured=CAST(:data AS jsonb) WHERE id=:id",
                                                     writes={"data": "memories.structured"}),
                                           dict(args, id=item['id'], data=json.dumps({**item["structured"], **data})))
            continue
        connection.execute(seed_text(connection, """
            INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,confirmed_at)
            SELECT :org,:owner_id,:child_id,'care_note',:content,CAST(:data AS jsonb),:confirm_status,
                   CASE WHEN :confirm_status='confirmed' THEN now() END
            WHERE EXISTS (SELECT 1 FROM child_guardians WHERE (org_id,user_id,child_id)=(:org,:owner_id,:child_id))
        """, writes={"content": "memories.content", "data": "memories.structured"}), args)


if __name__ == "__main__":
    with transaction() as connection:
        seed_care_notes(connection)
