"""계정 행을 읽어요. 가입·소속 변경도 이 저장소에 모아요."""

import logging
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import access_log, media, signup, sms
from app.core.constants import CONSENT_VERSION, SIGNUP_PHONE_MESSAGE, SIGNUP_PHONE_WINDOW_SECONDS
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.log_policy import row_counts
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
    from app.modules.feed.feed import erase_comments, soft_delete
    user, key = SimpleNamespace(**member), {"user": member["id"]}
    posts = list(connection.scalars(text("SELECT id FROM feed_posts WHERE author_id=:user AND deleted_at IS NULL FOR UPDATE"), key))
    names = []
    for post_id in posts:
        # 글을 지우면 사진 행도 지워져요. FK CASCADE로 얼굴 행과 그 얼굴에서 만든 학습 자료도 같이 지워져요.
        names.extend(soft_delete(connection, user, post_id, reason="withdrawn"))
    # 예전에 지운 글에 사진 행이 남아 있으면 같이 지워요.
    photo_ids = list(connection.scalars(text("""SELECT p.id FROM feed_photos p
        JOIN feed_posts f ON f.id=p.post_id WHERE f.author_id=:user"""), key))
    connection.execute(text("DELETE FROM feed_photo_children WHERE photo_id=ANY(:ids)"), {"ids": photo_ids})
    names.extend(connection.scalars(text("DELETE FROM feed_photos WHERE id=ANY(:ids) RETURNING storage_path"), {"ids": photo_ids}))
    if names:
        forget(user.org_id)
    # 남이 답글을 단 댓글은 내용만 지우고 자리를 남겨요. 남의 답글이 뜻 없이 혼자 남지 않게요.
    connection.execute(text("""DELETE FROM feed_comments c WHERE author_id=:user AND NOT EXISTS(
        SELECT 1 FROM feed_comments a WHERE a.parent_id=c.id AND a.deleted_at IS NULL AND a.author_id<>:user)"""), key)
    erase_comments(connection, "author_id=:user", **key)
    connection.execute(text("DELETE FROM feed_comment_likes WHERE user_id=:user"), key)
    connection.execute(text("DELETE FROM feed_likes WHERE user_id=:user"), key)
    return names + list(connection.scalars(text("DELETE FROM growth_videos WHERE requester_id=:user RETURNING storage_path"), key))


def withdraw(account_id, password=None):
    with transaction() as connection:
        names = withdraw_in(connection, account_id, password)
    media.remove_files(names)


def withdraw_in(connection, account_id, password=None, *, check=True):
    """탈퇴 한 건을 받은 연결 안에서 처리하고 지울 파일 이름을 돌려줘요. check=False는 백업 복원 뒤 다시 적용할 때만 써요."""
    from app.maintenance.withdraw_child import clear_faces
    from app.modules.feed.feed import record
    from app.modules.photos.class_photos import lock_org
    names = []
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
    if check:
        signup.check_withdrawal(account, password, last)
    mine = "(SELECT id FROM users WHERE account_id=:account)"
    posts = f"(SELECT id FROM feed_posts WHERE author_id IN {mine})"
    photos = f"(SELECT id FROM feed_photos WHERE post_id IN {posts})"
    targets = dict(tags=f"feed_photo_children WHERE photo_id IN {photos}", photos=f"feed_photos WHERE post_id IN {posts}",
                   posts=f"feed_posts WHERE author_id IN {mine} AND deleted_at IS NULL",
                   comments=f"feed_comments WHERE author_id IN {mine} AND deleted_at IS NULL",
                   comment_likes=f"feed_comment_likes WHERE user_id IN {mine}", likes=f"feed_likes WHERE user_id IN {mine}",
                   videos=f"growth_videos WHERE requester_id IN {mine}", consents=f"user_consents WHERE user_id IN {mine}",
                   guardians=f"child_guardians WHERE user_id IN {mine}", rules=f"memory_rules WHERE owner_id IN {mine}",
                   memories=f"memories WHERE owner_id IN {mine} AND (content<>'' OR structured<>'{{}}'::jsonb)",
                   joins="join_requests WHERE account_id=:account", phones="phone_verifications WHERE phone=:phone",
                   identity="accounts WHERE id=:account AND (phone IS NOT NULL OR kakao_id IS NOT NULL OR password_hash IS NOT NULL)")
    params = dict(key, phone=account.phone)
    before = row_counts(connection, targets, params)
    for member in members:
        names.extend(_delete_content(connection, member))
    # 기억해 둔 정보(말투·돌봄 메모·거절 이유)와 내 응대 규칙도 탈퇴와 함께 지워요. 규칙 제안 카드에 적힌 규칙 글도 비워요.
    connection.execute(text(f"""UPDATE memories SET deleted_at=now(),content='',structured='{{}}'::jsonb
        WHERE owner_id IN {mine} AND deleted_at IS NULL"""), key)
    connection.execute(text(f"""UPDATE cards SET draft=jsonb_build_object('summary','')
        WHERE kind='rule_proposal' AND assignee_id IN {mine}"""), key)
    connection.execute(text(f"DELETE FROM memory_rules WHERE owner_id IN {mine}"), key)
    children = list(connection.execute(text("""
        SELECT DISTINCT c.id,c.org_id FROM children c JOIN child_guardians g
        ON (g.child_id,g.org_id)=(c.id,c.org_id) JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
        WHERE u.account_id=:account ORDER BY c.org_id,c.id
    """), key).mappings())
    connection.execute(text("DELETE FROM child_guardians WHERE user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
    connection.execute(text("DELETE FROM user_consents WHERE user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
    connection.execute(text("DELETE FROM refresh_tokens WHERE account_id=:account OR user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
    connection.execute(text("DELETE FROM push_devices WHERE user_id IN (SELECT id FROM users WHERE account_id=:account)"), key)
    connection.execute(text("UPDATE users SET is_active=false,token_version=token_version+1,last_used_at=NULL WHERE account_id=:account"), key)
    connection.execute(text("DELETE FROM join_requests WHERE account_id=:account"), key)
    connection.execute(text("""UPDATE invites SET revoked_at=coalesce(revoked_at,now()) WHERE used_at IS NULL AND
        (phone=:phone OR created_by IN (SELECT id FROM users WHERE account_id=:account))"""), {**key, "phone": account.phone})
    auto_tags = 0
    for child in children:
        agreed = connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM child_guardians g
            JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
            JOIN user_consents s ON (s.user_id,s.org_id)=(u.id,u.org_id)
            WHERE g.child_id=:child AND g.org_id=:org AND u.is_active AND u.role='parent'
            AND s.item='child_face' AND s.terms_version=:version)"""),
            {"child": child["id"], "org": child["org_id"], "version": CONSENT_VERSION})
        if not agreed:
            source = dict(n="feed_photo_children WHERE child_id=:id AND org_id=:org_id")
            tagged = row_counts(connection, source, child)
            clear_faces(connection, child["id"], child["org_id"])
            left = row_counts(connection, source, child)
            if tagged and left:
                auto_tags += tagged["n"] - left["n"]
    connection.execute(text("DELETE FROM phone_verifications WHERE phone=:phone"), {"phone": account.phone})
    connection.execute(text("""UPDATE accounts SET phone=NULL,password_hash=NULL,kakao_id=NULL,phone_verified_at=NULL,
        display_name='탈퇴한 사용자',is_active=false,deleted_at=now(),token_version=token_version+1,join_failures='{}'
        WHERE id=:account"""), key)
    for member in members:
        record(connection, SimpleNamespace(**member), "member_withdrawn")
    after = row_counts(connection, targets, params)
    if before and after:
        deleted = {k: before[k] - after[k] for k in targets}
        logging.getLogger(__name__).info("withdrawn removed_tag_count=%d due=%s deleted=%s remaining_counts=%s",
                                         deleted["tags"] + auto_tags, before, deleted, after)
    return names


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
        if count:
            access_log.mark(result="reissued")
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
