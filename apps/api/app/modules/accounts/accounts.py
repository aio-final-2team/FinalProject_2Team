"""계정 행을 읽어요. 가입·소속 변경도 이 저장소에 모아요."""

from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import signup, sms
from app.core.constants import SIGNUP_PHONE_MESSAGE, SIGNUP_PHONE_WINDOW_SECONDS
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.signup import Account


def get_account(account_id):
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM accounts WHERE id=:id"),
                                 {"id": account_id}).mappings().one_or_none()
        return Account(**row) if row else None


def by_phone(phone):
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM accounts WHERE phone=:phone AND is_active"),
                                 {"phone": phone}).mappings().one_or_none()
        return Account(**row) if row else None


def _phone_lock(connection, phone):
    # 같은 번호의 재발급·확인을 직렬화해서 시간당 횟수와 오답 횟수를 지켜요.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:phone,0))"), {"phone": phone})


def start_phone(phone):
    with transaction() as connection:
        _phone_lock(connection, phone)
        count = connection.scalar(text("""
            SELECT count(*) FROM phone_verifications WHERE phone=:phone AND purpose='signup' AND created_at>:since
        """), {"phone": phone, "since": signup.now() - timedelta(seconds=SIGNUP_PHONE_WINDOW_SECONDS)})
        row, code = signup.phone_challenge(phone, count)
        sms.send(phone, SIGNUP_PHONE_MESSAGE.format(code=code))
        connection.execute(text("UPDATE phone_verifications SET expires_at=least(expires_at,:at) WHERE phone=:phone"),
                           {"phone": phone, "at": row.created_at})
        connection.execute(text("""
            INSERT INTO phone_verifications(id,phone,purpose,code_hash,expires_at,created_at)
            VALUES (:id,:phone,'signup',:code_hash,:expires_at,:created_at)
        """), vars(row))
        return code


def verify_phone(phone, code):
    with transaction() as connection:
        _phone_lock(connection, phone)
        found = connection.execute(text("""
            SELECT * FROM phone_verifications WHERE phone=:phone AND purpose='signup' AND verified_at IS NULL
            ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE
        """), {"phone": phone}).mappings().one_or_none()
        row = signup.PhoneVerification(**found) if found else None
        error = signup.check_phone_code(row, code)
        if row:
            connection.execute(text("UPDATE phone_verifications SET attempts=:attempts,verified_at=:verified_at WHERE id=:id"),
                               vars(row))
    if error:
        raise error


def create_account(phone, display_name, password_hash, kakao_id):
    try:
        with transaction() as connection:
            connection.execute(text("UPDATE accounts SET phone=NULL WHERE phone=:phone AND NOT is_active"), {"phone": phone})
            if kakao_id:
                connection.execute(text("UPDATE accounts SET kakao_id=NULL WHERE kakao_id=:kakao AND NOT is_active"),
                                   {"kakao": kakao_id})
            row = connection.execute(text("""
                INSERT INTO accounts(phone,display_name,password_hash,kakao_id,phone_verified_at)
                VALUES (:phone,:name,:password,:kakao,:at) RETURNING *
            """), {"phone": phone, "name": display_name, "password": password_hash,
                   "kakao": kakao_id, "at": signup.now()}).mappings().one()
            return Account(**row)
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "accounts_phone_key":
            raise ApiError(409, "PHONE_TAKEN", "이미 가입한 번호예요. 로그인해 주세요.") from None
        if constraint == "accounts_kakao_id_key":
            raise ApiError(409, "KAKAO_TAKEN", "이미 다른 계정에 연결한 카카오예요.") from None
        raise


def pending_invites(phone):
    with transaction() as connection:
        return connection.scalar(text("""
            SELECT count(*) FROM invites WHERE phone=:phone AND expires_at>:now AND used_at IS NULL AND revoked_at IS NULL
        """), {"phone": phone, "now": signup.now()})


def memberships(account_id, *, user_id=None):
    predicate = "u.account_id=:id" if account_id else "u.id=:id"
    with transaction() as connection:
        rows = connection.execute(text(f"""
            SELECT u.id AS user_id,u.org_id,o.name AS org_name,u.role FROM users u
            JOIN organizations o ON o.id=u.org_id WHERE u.is_active AND {predicate}
            ORDER BY u.last_used_at DESC NULLS LAST,u.id
        """), {"id": account_id or user_id}).mappings()
        return [dict(row) for row in rows]


def select_membership(account_id, user_id):
    with transaction() as connection:
        found = connection.scalar(text("""
            UPDATE users SET last_used_at=clock_timestamp() WHERE id=:user AND account_id=:account AND is_active RETURNING id
        """), {"account": account_id, "user": user_id})
        if found is None:
            raise ApiError(404, "NOT_FOUND")
