"""원 개설과 명단 변경을 기관 범위 안에서 원자적으로 저장해요."""

import json
from datetime import datetime

from sqlalchemy import text

from app.core import onboarding as rules, scope
from app.core.config import settings
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.cards.cards import hand_over_class


def directory(q, region, limit):
    with transaction() as connection:
        return [dict(row) for row in connection.execute(text("""
            SELECT d.*, EXISTS(SELECT 1 FROM organizations o WHERE o.directory_id=d.id) AS claimed
            FROM org_directory d WHERE strpos(lower(d.name),lower(:q))>0
              AND strpos(lower(coalesce(d.region,'')),lower(:region))>0
            ORDER BY d.name COLLATE "C",d.id LIMIT :limit
        """), {"q": q, "region": region, "limit": limit}).mappings()]


def _directory(connection, directory_id):
    return connection.execute(text("""
        SELECT d.*, EXISTS(SELECT 1 FROM organizations o WHERE o.directory_id=d.id) AS claimed
        FROM org_directory d WHERE d.id=:id
    """), {"id": directory_id}).mappings().one_or_none()


def _event(connection, user, action, **detail):
    connection.execute(text("""
        INSERT INTO events(org_id,actor_type,actor_id,action,detail)
        VALUES (:org,'user',:user,:action,CAST(:detail AS jsonb))
    """), {"org": user.org_id, "user": user.id, "action": action, "detail": json.dumps(detail, default=str)})


def open_director(account, body):
    with transaction() as connection:
        row = _directory(connection, body.directory_id)
    # 외부 확인은 행 잠금 밖에서 하고, 저장 직전 선점 여부를 다시 확인해요.
    rules.verify_director(row, body)
    with transaction() as connection:
        from app.modules.accounts.accounts import _locked_account
        _locked_account(connection, account.id)
        connection.execute(text("SELECT id FROM org_directory WHERE id=:id FOR UPDATE"), {"id": body.directory_id})
        row = _directory(connection, body.directory_id)
        rules.unclaimed(row)
        org_id = connection.scalar(text("""
            INSERT INTO organizations(name,kind,region,is_virtual,directory_id,business_no,verified_at,verified_method)
            VALUES (:name,:kind,:region,:virtual,:directory,:business,clock_timestamp(),:method) RETURNING id
        """), {"name": row["name"], "kind": row["kind"], "region": row["region"], "virtual": row["source"] == "virtual",
               "directory": body.directory_id, "business": body.business_no.replace("-", ""),
               "method": settings.business_verifier})
        member = connection.execute(text("""
            INSERT INTO users(org_id,role,title,display_name,account_id)
            VALUES (:org,'director','원장',:name,:account) RETURNING id,org_id
        """), {"org": org_id, "name": account.display_name, "account": account.id}).mappings().one()
        from types import SimpleNamespace
        _event(connection, SimpleNamespace(**member), "director_verified", directory_id=body.directory_id,
               method=settings.business_verifier)
        return member["id"]


def org_phone(org_id):
    with transaction() as connection:
        return connection.scalar(text("SELECT phone FROM organizations WHERE id=:org"), {"org": org_id})


def set_org_phone(user, phone):
    with transaction() as connection:
        connection.execute(text("UPDATE organizations SET phone=:phone WHERE id=:org"), {"org": user.org_id, "phone": phone})
    return phone


def create_classroom(user, body):
    with transaction() as connection:
        row = connection.execute(text("""
            INSERT INTO classrooms(org_id,name,age_group,school_year) VALUES (:org,:name,:age_group,:school_year)
            ON CONFLICT (org_id,school_year,name) DO NOTHING RETURNING *
        """), {"org": user.org_id, **body.model_dump()}).mappings().one_or_none()
        if row is None:
            rules.classroom_conflict()
        _event(connection, user, "classroom_created", classroom_id=row["id"])
        return dict(row)


def _staff_scope(connection, user, classroom_id, user_id):
    scope.classroom_in_scope(user, classroom_id, connection=connection)
    teacher = connection.scalar(text("""
        SELECT id FROM users WHERE id=:id AND org_id=:org AND role='teacher' AND is_active
    """), {"id": user_id, "org": user.org_id})
    if teacher is None:
        raise ApiError(404, "NOT_FOUND")


def assign_staff(user, classroom_id, user_id, is_homeroom):
    with transaction() as connection:
        _staff_scope(connection, user, classroom_id, user_id)
        row = connection.execute(text("""
            INSERT INTO classroom_staff(org_id,classroom_id,user_id,is_homeroom) VALUES (:org,:class,:teacher,:homeroom)
            ON CONFLICT (classroom_id,user_id) DO UPDATE SET is_homeroom=excluded.is_homeroom,valid_from=NULL,valid_to=NULL
            RETURNING *
        """), {"org": user.org_id, "class": classroom_id, "teacher": user_id, "homeroom": is_homeroom}).mappings().one()
        _event(connection, user, "classroom_staff_assigned", classroom_id=classroom_id, user_id=user_id,
               is_homeroom=is_homeroom)
        hand_over_class(connection, user, classroom_id, arrived=user_id)
        return dict(row)


def remove_staff(user, classroom_id, user_id):
    with transaction() as connection:
        _staff_scope(connection, user, classroom_id, user_id)
        removed = connection.execute(
            text("DELETE FROM classroom_staff WHERE org_id=:org AND classroom_id=:class AND user_id=:teacher"),
            {"org": user.org_id, "class": classroom_id, "teacher": user_id}).rowcount
        _event(connection, user, "classroom_staff_assigned", classroom_id=classroom_id, user_id=user_id, removed=True)
        if removed:  # 반에 없던 선생님이면 원장이 일부러 맡긴 글이라 옮기지 않아요
            hand_over_class(connection, user, classroom_id, previous=user_id)


def _roster_classroom(connection, user, classroom_id):
    row = scope.classroom_in_scope(user, classroom_id, connection=connection)
    if user.role == "teacher":
        homeroom = connection.scalar(text("""
            SELECT EXISTS(SELECT 1 FROM classroom_staff WHERE org_id=:org AND classroom_id=:class AND user_id=:user
                AND is_homeroom AND (valid_from IS NULL OR valid_from<=:today) AND (valid_to IS NULL OR valid_to>=:today))
        """), {"org": user.org_id, "class": classroom_id, "user": user.id, "today": datetime.now(KST).date()})
        scope._checked(user, row, homeroom, "classroom", classroom_id)


def create_child(user, body):
    with transaction() as connection:
        _roster_classroom(connection, user, body.classroom_id)
        row = connection.execute(text("""
            INSERT INTO children(org_id,classroom_id,display_name,birth_date,is_virtual)
            SELECT :org,:classroom_id,:display_name,:birth_date,is_virtual FROM organizations WHERE id=:org RETURNING *
        """), {"org": user.org_id, **body.model_dump()}).mappings().one()
        _event(connection, user, "child_registered", child_id=row["id"], classroom_id=row["classroom_id"])
        return dict(row)


def patch_child(user, child_id, body):
    with transaction() as connection:
        connection.execute(text("SELECT id FROM children WHERE id=:id AND org_id=:org FOR UPDATE"),
                           {"id": child_id, "org": user.org_id})
        row = scope.child_in_scope(user, child_id, connection=connection)
        _roster_classroom(connection, user, row["classroom_id"])
        values = body.model_dump(exclude_unset=True)
        rules.check_child_move(user, row["classroom_id"], values)
        if "classroom_id" in values:
            _roster_classroom(connection, user, values["classroom_id"])
        updated = {**row, **values}
        saved = connection.execute(text("""
            UPDATE children SET classroom_id=:classroom_id,display_name=:display_name,birth_date=:birth_date
            WHERE id=:id AND org_id=:org_id RETURNING *
        """), updated).mappings().one()
        _event(connection, user, "child_updated", child_id=child_id, fields=sorted(values))
        return dict(saved)
