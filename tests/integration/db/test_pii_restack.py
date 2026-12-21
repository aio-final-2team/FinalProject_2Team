"""[TEST] develop의 누락 보호자 보충도 원 이름과 암호화 경계를 지켜요."""
from uuid import uuid5

from sqlalchemy import text

from app.core.pii_fields import read_value, write_row
from app.mock import seed
from db.seeds.fill import seed_guardians


def test_fill_guardians_encrypts_names_and_preserves_renamed_children(seeded_db):
    children = [c for c in seed.CHILDREN if not c["guardian_ids"]]
    first, renamed = children[:2]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET display_name=:display_name WHERE id=:id"),
                     write_row({"display_name": "[TEST] 바뀐 이름"}, "children") | {"id": renamed["id"]})
        seed_guardians(conn)
        user_id = uuid5(first["id"], "guardian")
        row = conn.execute(text("SELECT display_name FROM users WHERE id=:id"), {"id": user_id}).one()
        assert row.display_name.startswith("enc:v1:")
        assert read_value(row.display_name, "users.display_name") == first["display_name"] + " 보호자"
        assert not conn.scalar(text("SELECT EXISTS(SELECT FROM users WHERE id=:id)"),
                               {"id": uuid5(renamed["id"], "guardian")})
        seed_guardians(conn)
        assert conn.scalar(text("SELECT count(*) FROM child_guardians WHERE child_id=:id AND user_id=:user"),
                           {"id": first["id"], "user": user_id}) == 1
