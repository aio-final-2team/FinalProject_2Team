"""초기화 없이 기존 시연·QA 원의 빈 시드 값만 보충해요."""
from uuid import uuid5

from argon2 import PasswordHasher
from sqlalchemy import text

from app.core.config import settings
from app.core.consents import required_items
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.pii_fields import read_value, write_row
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from db.seeds.care_notes import seed_care_notes
from db.seeds.demo import seed_busy_blocks
from db.seeds.documents import seed_vectors
from db.seeds.org_directory import seed_birth_dates


def seed_guardians(connection, convert=lambda value: value, prefix="", password=seed.DEMO_PASSWORD):
    """보호자 요청 표에 처음부터 없던 아동만. 새로 만든 가상 계정에만 연결과 필수 동의를 넣어요."""
    for child in seed.CHILDREN:
        if child["guardian_ids"]:
            continue
        args = {"org": convert(seed.ORG), "child": convert(child["id"]), "name": child["display_name"],
                "user": convert(uuid5(child["id"], "guardian")), "login": prefix + "parent-" + child["id"].hex[-4:],
                "hash": PasswordHasher().hash(password), "version": CONSENT_VERSION}
        stored_name = connection.scalar(text("SELECT display_name FROM children WHERE org_id=:org AND id=:child AND is_virtual"), args)
        if stored_name is None or read_value(stored_name, "children.display_name") != child["display_name"]:
            continue
        args["name"] = stored_name
        args["guardian_name"] = write_row({"display_name": child["display_name"] + " 보호자"}, "users")["display_name"]
        if connection.scalar(text("""
            INSERT INTO users(id,org_id,role,login_id,display_name,password_hash)
            SELECT :user,:org,'parent',:login,:guardian_name,:hash FROM children
            WHERE org_id=:org AND id=:child AND is_virtual AND display_name=:name
              AND NOT EXISTS (SELECT 1 FROM child_guardians WHERE org_id=:org AND child_id=:child)
              AND NOT EXISTS (SELECT 1 FROM events WHERE org_id=:org AND action='photo_scope_changed'
                  AND detail->>'child_id'=CAST(:child AS text) AND detail->>'withdrawn'='true')
            ON CONFLICT DO NOTHING RETURNING id
        """), args):
            connection.execute(text("""INSERT INTO child_guardians(child_id,org_id,user_id,relation)
                VALUES (:child,:org,:user,'other')"""), args)
            connection.execute(text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
                VALUES (:org,:user,:item,:version)"""), [args | {"item": item} for item in required_items("parent")])


def fill_existing(connection, org=None, *, qa_password=None):
    def convert(value):
        return qa_id(org["tag"], value) if org else value

    org_id = convert(seed.ORG)
    if not connection.scalar(text("SELECT is_virtual FROM organizations WHERE id=:org FOR UPDATE"), {"org": org_id}):
        return
    seed_birth_dates(connection, convert)
    seed_busy_blocks(connection, convert)
    if org is None:
        seed_guardians(connection)
    elif qa_password:
        seed_guardians(connection, convert, org["login_prefix"], qa_password)
    seed_care_notes(connection, convert)
    seed_vectors(connection, org_id)
    return True


if __name__ == "__main__":
    with transaction() as connection:
        fill_existing(connection)
        if settings.qa_tools and settings.qa_password:
            from db.seeds.qa_orgs import fill_legacy_history, lock, template
            source = None
            for org in QA_ORGS:
                lock(connection, org)
                if fill_existing(connection, org, qa_password=settings.qa_password):
                    source = source or template(connection)
                    fill_legacy_history(connection, org, source)
