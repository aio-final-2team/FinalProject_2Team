"""가상 이웃 원은 데모·사람별 QA 원의 고정 ID 규칙을 함께 써요. 재실행해도 글은 덮지 않아요."""

from argon2 import PasswordHasher
from db.seeds.pii import seed_text
from sqlalchemy import text


from db.seeds.pii import name_value
from app.core.constants import CONSENT_VERSION
from app.core.consents import required_items
from app.mock import seed


def seed_neighborhood(connection, org=seed.ORG, convert=lambda value: value, *, region=seed.NEIGHBORHOOD_REGION,
                      name=seed.NEIGHBORHOOD_NAME, prefix="", password=seed.DEMO_PASSWORD):
    connection.execute(text("UPDATE organizations SET region=:region WHERE id=:org AND region IS NULL"),
                       {"org": org, "region": region})
    region = connection.scalar(text("SELECT region FROM organizations WHERE id=:org"), {"org": org})
    neighbor, classroom, parent, child = map(convert, (seed.NEIGHBORHOOD_ORG, seed.NEIGHBORHOOD_CLASS,
                                                       seed.NEIGHBORHOOD_PARENT, seed.NEIGHBORHOOD_CHILD))
    args = {"org": neighbor, "class": classroom, "parent": parent, "child": child, "name": name, "region": region,
            "login": prefix + seed.NEIGHBORHOOD_USER["login_id"], "hash": PasswordHasher().hash(password)}
    args.update(parent_name=name_value(connection, "새싹 보호자", "users.display_name"),
                child_name=name_value(connection, "새싹", "children.display_name"))
    for sql in (
        "INSERT INTO organizations(id,name,region,is_virtual) VALUES (:org,:name,:region,true) ON CONFLICT DO NOTHING",
        "INSERT INTO classrooms(id,org_id,name,age_group,school_year) VALUES (:class,:org,'새싹반',4,2026) ON CONFLICT DO NOTHING",
        """INSERT INTO users(id,org_id,role,login_id,display_name,password_hash)
           VALUES (:parent,:org,'parent',:login,:parent_name,:hash) ON CONFLICT DO NOTHING""",
        """INSERT INTO children(id,org_id,classroom_id,display_name,is_virtual) VALUES (:child,:org,:class,:child_name,true)
           ON CONFLICT DO NOTHING""",
        """INSERT INTO child_guardians(child_id,org_id,user_id,relation) SELECT :child,:org,:parent,'other'
           WHERE NOT EXISTS(SELECT 1 FROM events WHERE org_id=:org AND action='photo_scope_changed'
               AND detail->>'child_id'=CAST(:child AS text) AND detail->>'withdrawn'='true') ON CONFLICT DO NOTHING""",
    ):
        connection.execute(text(sql), args)
    if connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name='children' AND column_name='birth_date')""")):
        connection.execute(text("UPDATE children SET birth_date=:birth WHERE id=:child AND birth_date IS NULL"),
                           {"child": child, "birth": name_value(connection, seed.CHILDREN[0]["birth_date"], "children.birth_date")})
    for item in required_items("parent"):
        connection.execute(text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
            VALUES (:org,:parent,:item,:version) ON CONFLICT DO NOTHING"""),
            {**args, "item": item, "version": CONSENT_VERSION})
    for post in seed.NEIGHBORHOOD_POSTS:
        connection.execute(seed_text(connection, """INSERT INTO feed_posts
            (id,org_id,lane,author_id,body,share_neighborhood,created_at)
            VALUES (:id,:org,'org',:parent,:body,true,:now) ON CONFLICT DO NOTHING""", writes={'body': 'feed_posts.body'}),
            {**args, "id": convert(post["id"]), "body": post["body"], "now": seed.FEED_CREATED_AT})
