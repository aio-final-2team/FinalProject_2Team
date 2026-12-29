"""DB 계정과 내 정보. 표 정의는 DDL에만 두고 SQL 결과를 읽는다."""

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime
from secrets import token_urlsafe
from types import SimpleNamespace
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import text

from app.core.photos import profile_view
from app.core.schedule import KST

_passwords = PasswordHasher()
_DUMMY_PASSWORD_HASH = _passwords.hash(token_urlsafe(32))


def _transaction(connection=None):
    # 부른 쪽이 이미 연결을 쥐고 있으면 그 연결로 읽어요. 하나를 더 빌리면 몰릴 때 서로 기다리다 멈춰요.
    if connection is not None:
        return nullcontext(connection)
    # 비밀번호 함수는 mock도 써요. DB 입구는 실제 조회할 때만 불러요.
    from app.core.db import transaction
    return transaction()


def hash_password(password: str) -> str:
    return _passwords.hash(password)


def password_matches(password_hash: str | None, password: str) -> bool:
    try:
        _passwords.verify(password_hash or _DUMMY_PASSWORD_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


@dataclass(frozen=True)
class User:
    id: UUID
    org_id: UUID
    role: str
    login_id: str | None
    display_name: str
    password_hash: str | None
    token_version: int
    is_active: bool
    account_id: UUID | None = None


def _user(row):
    return User(**{name: row[name] for name in User.__dataclass_fields__}) if row else None


def get_user(user_id: UUID, connection=None) -> User | None:
    from app.core.db import single_read

    with nullcontext(connection) if connection is not None else single_read() as connection:
        return _user(connection.execute(text("SELECT * FROM users WHERE id=:id"),
                                        {"id": user_id}).mappings().one_or_none())


def authenticate(login_id: str, password: str) -> User | None:
    with _transaction() as connection:
        user = _user(connection.execute(text("SELECT * FROM users WHERE login_id=:login_id"),
                                        {"login_id": login_id}).mappings().one_or_none())
    active = user is not None and user.is_active and user.password_hash is not None
    if not password_matches(user.password_hash if active else None, password):
        return None
    return user if active else None


def classroom_ids_of(teacher_id: UUID, on: date | None = None, connection=None) -> list[UUID]:
    with _transaction(connection) as connection:
        return list(connection.scalars(text("""
            SELECT s.classroom_id FROM classroom_staff s
            JOIN users u ON (u.id, u.org_id)=(s.user_id, s.org_id)
            WHERE u.id=:id AND u.role='teacher' AND u.is_active
              AND (s.valid_from IS NULL OR s.valid_from<=:on)
              AND (s.valid_to IS NULL OR s.valid_to>=:on)
            ORDER BY s.classroom_id
        """), {"id": teacher_id, "on": on or datetime.now(KST).date()}))


def teachers_of(org_id: UUID, on: date | None = None, connection=None) -> list[dict]:
    """같은 기관의 활성 선생님과 오늘 맡은 반(70번 API). 연락처·로그인 ID는 넣지 않아요."""
    with _transaction(connection) as connection:
        rows = connection.execute(text("""
            SELECT u.id, u.display_name,
                   coalesce(json_agg(json_build_object('id', c.id, 'name', c.name) ORDER BY c.name COLLATE "C", c.id)
                            FILTER (WHERE c.id IS NOT NULL), CAST('[]' AS json)) AS classrooms
            FROM users u
            LEFT JOIN classroom_staff s ON (s.user_id, s.org_id)=(u.id, u.org_id)
              AND (s.valid_from IS NULL OR s.valid_from<=:on)
              AND (s.valid_to IS NULL OR s.valid_to>=:on)
            LEFT JOIN classrooms c ON (c.id, c.org_id)=(s.classroom_id, s.org_id)
            WHERE u.org_id=:org AND u.role='teacher' AND u.is_active
            GROUP BY u.id, u.display_name
            ORDER BY u.display_name COLLATE "C", u.id
        """), {"org": org_id, "on": on or datetime.now(KST).date()}).mappings()
        return [dict(row) for row in rows]


def classrooms_of(org_id: UUID, connection=None) -> list[dict]:
    """같은 기관의 모든 반. 맡은 선생님이 아직 없는 반은 선생님 목록만으로는 알 수 없어요."""
    with _transaction(connection) as connection:
        return [dict(row) for row in connection.execute(text("""
            SELECT id, name FROM classrooms WHERE org_id=:org ORDER BY name COLLATE "C", id
        """), {"org": org_id}).mappings()]


def classroom_names(ids, connection=None) -> dict[UUID, str]:
    """반 번호 → 반 이름. 보호자 화면이 아이 옆에 반 이름을 보이게 로그인·내 정보 응답에 실어요."""
    if not ids:
        return {}
    with _transaction(connection) as connection:
        return {row["id"]: row["name"] for row in connection.execute(
            text("SELECT id, name FROM classrooms WHERE id = ANY(:ids)"), {"ids": list(ids)}).mappings()}


def children_of(parent_id: UUID, connection=None) -> list[SimpleNamespace]:
    with _transaction(connection) as connection:
        rows = connection.execute(text("""
            SELECT c.id, c.display_name, c.classroom_id, c.birth_date, c.profile_photo_path FROM children c
            JOIN child_guardians g ON (g.child_id, g.org_id)=(c.id, c.org_id)
            JOIN users u ON (u.id, u.org_id)=(g.user_id, g.org_id)
            WHERE u.id=:id AND u.role='parent' AND u.is_active ORDER BY c.id
        """), {"id": parent_id}).mappings()
        return [SimpleNamespace(**{key: value for key, value in row.items() if key != "profile_photo_path"},
                                profile_photo=profile_view(row["id"], row["profile_photo_path"])) for row in rows]
