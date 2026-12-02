"""계정 행을 읽어요. 가입·소속 변경도 이 저장소에 모아요."""

from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import media, signup, sms
from app.core.constants import CONSENT_VERSION, SIGNUP_PHONE_MESSAGE, SIGNUP_PHONE_WINDOW_SECONDS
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


def by_kakao(kakao_id):
    with transaction() as connection:
        row = connection.execute(text("SELECT * FROM accounts WHERE kakao_id=:kakao AND is_active"),
                                 {"kakao": kakao_id}).mappings().one_or_none()
        return Account(**row) if row else None


def _locked_account(connection, account_id):
    row = connection.execute(text("SELECT * FROM accounts WHERE id=:id FOR UPDATE"),
                             {"id": account_id}).mappings().one_or_none()
    return signup.active_account(Account(**row) if row else None)


def link_kakao(account_id, kakao_id):
    try:
        with transaction() as connection:
            _locked_account(connection, account_id)
            connection.execute(text("UPDATE accounts SET kakao_id=:kakao WHERE id=:id"),
                               {"id": account_id, "kakao": kakao_id})
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != "accounts_kakao_id_key":
            raise
        raise ApiError(409, "KAKAO_TAKEN", "이미 다른 계정에 연결한 카카오예요.") from None


def unlink_kakao(account_id):
    with transaction() as connection:
        signup.check_unlink(_locked_account(connection, account_id))
        connection.execute(text("UPDATE accounts SET kakao_id=NULL WHERE id=:id"), {"id": account_id})


def _delete_content(connection, member):
    from agents.photos.org_model import forget
    from app.modules.feed.feed import soft_delete
    user, key = SimpleNamespace(**member), {"user": member["id"]}
    posts = list(connection.scalars(text("SELECT id FROM feed_posts WHERE author_id=:user AND deleted_at IS NULL FOR UPDATE"), key))
    for post_id in posts:
        soft_delete(connection, user, post_id, reason="withdrawn")
    photo_ids = list(connection.scalars(text("""SELECT p.id FROM feed_photos p
        JOIN feed_posts f ON f.id=p.post_id WHERE f.author_id=:user"""), key))
    connection.execute(text("DELETE FROM feed_photo_children WHERE photo_id=ANY(:ids)"), {"ids": photo_ids})
    # 사진 삭제의 FK CASCADE로 얼굴 행과 그 얼굴에서 만든 학습 자료도 지워요.
    names = list(connection.scalars(text("DELETE FROM feed_photos WHERE id=ANY(:ids) RETURNING storage_path"), {"ids": photo_ids}))
    if photo_ids:
        forget(user.org_id)
    connection.execute(text("DELETE FROM feed_comments WHERE author_id=:user"), key)
    connection.execute(text("DELETE FROM feed_likes WHERE user_id=:user"), key)
    return names + list(connection.scalars(text("DELETE FROM growth_videos WHERE requester_id=:user RETURNING storage_path"), key))


def withdraw(account_id, password=None):
    from app.maintenance.withdraw_child import clear_faces
    from app.modules.feed.feed import record
    from app.modules.photos.class_photos import lock_org
    names = []
    with transaction() as connection:
        account = _locked_account(connection, account_id)
        key = {"account": account_id}
        members = list(connection.execute(text("SELECT * FROM users WHERE account_id=:account ORDER BY org_id,id"),
                                          key).mappings())
        # 같은 원 원장들의 동시 탈퇴와 사진 작업을 원 순서대로 잠가요.
        for org in sorted({m["org_id"] for m in members}):
            connection.execute(text("SELECT id FROM organizations WHERE id=:org FOR UPDATE"), {"org": org})
            lock_org(connection, org)
        last = any(m["is_active"] and m["role"] == "director" and not connection.scalar(text("""
            SELECT EXISTS(SELECT 1 FROM users WHERE org_id=:org AND role='director' AND is_active
                          AND account_id IS DISTINCT FROM CAST(:account AS uuid))
        """), {**key, "org": m["org_id"]}) for m in members)
        signup.check_withdrawal(account, password, last)
        for member in members:
            names.extend(_delete_content(connection, member))
        children = list(connection.execute(text("""
            SELECT DISTINCT c.id,c.org_id FROM children c JOIN child_guardians g
            ON (g.child_id,g.org_id)=(c.id,c.org_id) JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
            WHERE u.account_id=:account ORDER BY c.org_id,c.id
        """), key).mappings())
        connection.execute(text("DELETE FROM child_guardians WHERE user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
        connection.execute(text("DELETE FROM user_consents WHERE user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
        connection.execute(text("UPDATE users SET is_active=false,token_version=token_version+1,last_used_at=NULL WHERE account_id=:account"), key)
        connection.execute(text("DELETE FROM join_requests WHERE account_id=:account"), key)
        connection.execute(text("""UPDATE invites SET revoked_at=coalesce(revoked_at,now()) WHERE used_at IS NULL AND
            (phone=:phone OR created_by IN (SELECT id FROM users WHERE account_id=:account))"""), {**key, "phone": account.phone})
        for child in children:
            agreed = connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM child_guardians g
                JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
                JOIN user_consents s ON (s.user_id,s.org_id)=(u.id,u.org_id)
                WHERE g.child_id=:child AND g.org_id=:org AND u.is_active AND u.role='parent'
                AND s.item='child_face' AND s.terms_version=:version)"""),
                {"child": child["id"], "org": child["org_id"], "version": CONSENT_VERSION})
            if not agreed:
                clear_faces(connection, child["id"], child["org_id"])
        connection.execute(text("DELETE FROM phone_verifications WHERE phone=:phone"), {"phone": account.phone})
        connection.execute(text("""UPDATE accounts SET phone=NULL,password_hash=NULL,kakao_id=NULL,phone_verified_at=NULL,
            display_name='탈퇴한 사용자',is_active=false,deleted_at=now(),token_version=token_version+1,join_failures='{}'
            WHERE id=:account"""), key)
        for member in members:
            record(connection, SimpleNamespace(**member), "member_withdrawn")
    media.remove_files(names)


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
