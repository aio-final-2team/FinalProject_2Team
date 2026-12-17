"""가상 명단을 넣고 기존 시연·QA 원을 각자의 명단 줄에 연결해요."""

from sqlalchemy import text


from db.seeds.pii import name_value
from app.core.onboarding import virtual_directory


def seed_org_directory(connection):
    # 과거 판의 왕복 시험에서도 시연 시드를 쓸 수 있게 해요.
    if not connection.scalar(text("SELECT to_regclass('public.org_directory') IS NOT NULL")):
        return
    for row in virtual_directory():
        connection.execute(text("""
            INSERT INTO org_directory(id,source,source_code,name,kind,address,region,phone)
            VALUES (:id,:source,:source_code,:name,:kind,:address,:region,:phone) ON CONFLICT DO NOTHING
        """), row)
        if row["organization_id"]:
            connection.execute(text("""
                UPDATE organizations SET directory_id=:id WHERE id=:organization_id AND directory_id IS NULL
            """), row)


def seed_birth_dates(connection, convert=lambda value: value):
    from app.mock import seed
    if not connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name='children' AND column_name='birth_date')""")):
        return
    connection.execute(text("""
        UPDATE children SET birth_date=:birth_date WHERE org_id=:org AND id=:id AND is_virtual AND birth_date IS NULL
    """), [{"org": convert(seed.ORG), "id": convert(row["id"]),
            "birth_date": name_value(connection, row["birth_date"], "children.birth_date")} for row in seed.CHILDREN])
