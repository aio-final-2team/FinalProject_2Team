"""계정 행을 읽어요. 가입·소속 변경도 이 저장소에 모아요."""

import logging
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import access_log, media, signup, sms
from app.core.field_crypto import encrypt
from app.core.pii_fields import index_value, pii_json, read_row, read_rows, write_row
from app.core.constants import CONSENT_VERSION, SIGNUP_PHONE_MESSAGE, SIGNUP_PHONE_WINDOW_SECONDS
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.log_policy import row_counts
from app.core.signup import Account


# 일반 계정 조회에는 비밀번호 해시를 넣지 않아요. 인증 조회만 명시적으로 더해요.
PROFILE_COLUMNS = "id,phone,display_name,kakao_id,token_version,is_active,phone_verified_at,created_at,deleted_at,join_failures"


def _account(connection, where, params, *, credentials=False, lock=False):
    columns = PROFILE_COLUMNS + (",password_hash" if credentials else "")
    row = read_row(connection.execute(text(f"SELECT {columns} FROM accounts WHERE {where}" +
                         (" FOR UPDATE" if lock else "")), params).mappings().one_or_none(), "accounts")
    return Account(**row) if row else None


def get_account(account_id):
    """자격 정보를 확인할 때만 쓰는 인증 전용 조회예요."""
    with transaction() as connection:
        return _account(connection, "id=:id", {"id": account_id}, credentials=True)


def get_profile(account_id):
    with transaction() as connection:
        return _account(connection, "id=:id", {"id": account_id})


def by_phone(phone):
    with transaction() as connection:
        return _account(connection, "phone_index=:phone AND is_active",
                        {"phone": index_value(signup.normalize_phone(phone), "accounts.phone")}, credentials=True)


def by_kakao(kakao_id):
    with transaction() as connection:
        return _account(connection, "kakao_id_index=:kakao AND is_active",
                        {"kakao": index_value(kakao_id, "accounts.kakao_id")})


def _locked_account(connection, account_id, *, credentials=False):
    return signup.active_account(_account(connection, "id=:id", {"id": account_id},
                                         credentials=credentials, lock=True))


def link_kakao(account_id, kakao_id):
    try:
        with transaction() as connection:
            _locked_account(connection, account_id)
            connection.execute(text("UPDATE accounts SET kakao_id=:kakao,kakao_id_index=:kakao_index WHERE id=:id"),
                               {"id": account_id, "kakao": encrypt(kakao_id, field="accounts.kakao_id"),
                                "kakao_index": index_value(kakao_id, "accounts.kakao_id")})
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != "accounts_kakao_id_key":
            raise
        raise ApiError(409, "KAKAO_TAKEN", "이미 다른 계정에 연결한 카카오예요.") from None


def unlink_kakao(account_id):
    with transaction() as connection:
        signup.check_unlink(_locked_account(connection, account_id, credentials=True))
        connection.execute(text("UPDATE accounts SET kakao_id=NULL,kakao_id_index=NULL WHERE id=:id"), {"id": account_id})


def _delete_content(connection, member):
    from agents.photos.org_model import forget
    from app.modules.feed.feed import soft_delete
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
    connection.execute(text("DELETE FROM feed_comments WHERE author_id=:user"), key)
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
    account = _locked_account(connection, account_id, credentials=check)
    key = {"account": account_id}
    members = read_rows(connection.execute(text("SELECT id,org_id,role,display_name,account_id,is_active,token_version FROM users WHERE account_id=:account ORDER BY org_id,id"),
                                      key).mappings(), "users")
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
                   comments=f"feed_comments WHERE author_id IN {mine}", likes=f"feed_likes WHERE user_id IN {mine}",
                   videos=f"growth_videos WHERE requester_id IN {mine}", consents=f"user_consents WHERE user_id IN {mine}",
                   guardians=f"child_guardians WHERE user_id IN {mine}", rules=f"memory_rules WHERE owner_id IN {mine}",
                   memories=f"memories WHERE owner_id IN {mine} AND (content<>'' OR structured<>'{{}}'::jsonb)",
                   joins="join_requests WHERE account_id=:account", phones="phone_verifications WHERE phone_index=:phone",
                   identity="accounts WHERE id=:account AND (phone IS NOT NULL OR kakao_id IS NOT NULL OR password_hash IS NOT NULL)")
    params = dict(key, phone=index_value(account.phone, "phone_verifications.phone"))
    before = row_counts(connection, targets, params)
    for member in members:
        names.extend(_delete_content(connection, member))
    # 기억해 둔 정보(말투·돌봄 메모·거절 이유)와 내 응대 규칙도 탈퇴와 함께 지워요. 규칙 제안 카드에 적힌 규칙 글도 비워요.
    connection.execute(pii_json(f"""UPDATE memories SET deleted_at=now(),content=:_pii_content,structured='{{}}'::jsonb
        WHERE owner_id IN {mine} AND deleted_at IS NULL""", writes={'_pii_content': 'memories.content'}, defaults={'_pii_content': ''}), key)
    connection.execute(pii_json(f"""UPDATE cards SET draft=CAST(:_pii_draft AS jsonb)
        WHERE kind='rule_proposal' AND assignee_id IN {mine}""", writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"summary":""}'}), key)
    connection.execute(text(f"DELETE FROM memory_rules WHERE owner_id IN {mine}"), key)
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
        (phone_index=:phone OR created_by IN (SELECT id FROM users WHERE account_id=:account))"""), {**key, "phone": index_value(account.phone, "invites.phone")})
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
    connection.execute(text("DELETE FROM phone_verifications WHERE phone_index=:phone"), {"phone": index_value(account.phone, "phone_verifications.phone")})
    connection.execute(text("""UPDATE accounts SET phone=NULL,phone_index=NULL,password_hash=NULL,kakao_id=NULL,kakao_id_index=NULL,phone_verified_at=NULL,
        display_name=:gone_name,is_active=false,deleted_at=now(),token_version=token_version+1,join_failures='{}'
        WHERE id=:account"""), {**key, "gone_name": encrypt("탈퇴한 사용자", field="accounts.display_name")})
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
    phone = signup.normalize_phone(phone)
    phone_index = index_value(phone, "phone_verifications.phone")
    with transaction() as connection:
        _phone_lock(connection, phone_index)
        count = connection.scalar(text("""
            SELECT count(*) FROM phone_verifications WHERE phone_index=:phone AND purpose='signup' AND created_at>:since
        """), {"phone": phone_index, "since": signup.now() - timedelta(seconds=SIGNUP_PHONE_WINDOW_SECONDS)})
        row, code = signup.phone_challenge(phone, count)
        sms.send(phone, SIGNUP_PHONE_MESSAGE.format(code=code))
        connection.execute(text("UPDATE phone_verifications SET expires_at=least(expires_at,:at) WHERE phone_index=:phone"),
                           {"phone": phone_index, "at": row.created_at})
        connection.execute(text("""
            INSERT INTO phone_verifications(id,phone,phone_index,purpose,code_hash,expires_at,created_at)
            VALUES (:id,:phone,:phone_index,'signup',:code_hash,:expires_at,:created_at)
        """), write_row(vars(row), "phone_verifications"))
        if count:
            access_log.mark(result="reissued")
        return code


def verify_phone(phone, code):
    phone = signup.normalize_phone(phone)
    phone_index = index_value(phone, "phone_verifications.phone")
    with transaction() as connection:
        _phone_lock(connection, phone_index)
        found = connection.execute(text("""
            SELECT id,phone,purpose,code_hash,expires_at,created_at,attempts,verified_at FROM phone_verifications WHERE phone_index=:phone AND purpose='signup' AND verified_at IS NULL
            ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE
        """), {"phone": phone_index}).mappings().one_or_none()
        row = signup.PhoneVerification(**read_row(found, "phone_verifications")) if found else None
        error = signup.check_phone_code(row, code)
        if row:
            connection.execute(text("UPDATE phone_verifications SET attempts=:attempts,verified_at=:verified_at WHERE id=:id"),
                               vars(row))
    if error:
        raise error


def create_account(phone, display_name, password_hash, kakao_id):
    values = write_row({"phone": signup.normalize_phone(phone), "display_name": display_name,
                        "kakao_id": kakao_id, "password": password_hash, "at": signup.now()}, "accounts")
    try:
        with transaction() as connection:
            connection.execute(text("UPDATE accounts SET phone=NULL,phone_index=NULL WHERE phone_index=:phone_index AND NOT is_active"), values)
            if kakao_id:
                connection.execute(text("UPDATE accounts SET kakao_id=NULL,kakao_id_index=NULL WHERE kakao_id_index=:kakao_id_index AND NOT is_active"), values)
            account_id = connection.scalar(text("""
                INSERT INTO accounts(phone,phone_index,display_name,password_hash,kakao_id,kakao_id_index,phone_verified_at)
                VALUES (:phone,:phone_index,:display_name,:password,:kakao_id,:kakao_id_index,:at) RETURNING id
            """), values)
            return _account(connection, "id=:id", {"id": account_id}, credentials=True)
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
            SELECT count(*) FROM invites WHERE phone_index=:phone AND expires_at>:now AND used_at IS NULL AND revoked_at IS NULL
        """), {"phone": index_value(signup.normalize_phone(phone), "invites.phone"), "now": signup.now()})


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
