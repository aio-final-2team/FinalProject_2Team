"""초대·승인을 계정→초대→원아 순서로 잠그고 관련 알림과 함께 저장해요."""

from app.core.pii_fields import event_write, read_row
import json
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import text

from app.core import access_log, invites as rules, scope, signup, sms
from app.core.field_crypto import encrypt
from app.core.pii_fields import index_value, read_row, read_rows, write_row
from app.core.constants import SIGNUP_INVITE_MESSAGE
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.accounts.accounts import _account, _locked_account, _phone_lock
from app.modules.accounts.onboarding import _roster_classroom
from app.modules.notifications.notifications import enqueue


def _event(connection, org_id, actor_id, action, **detail):
    return dict(event_write(connection, """
        INSERT INTO events(org_id,actor_type,actor_id,action,detail,secure_detail)
        VALUES (:org,:type,:actor,:action,CAST(:detail AS jsonb),:secure_detail) RETURNING id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at,daily_note_id
    """, {"org": org_id, "type": "user" if actor_id else "system", "actor": actor_id,
           "action": action, "detail": json.dumps(detail, default=str)}, returning=True).mappings().one())


def _child(connection, user, child_id):
    row = read_row(connection.execute(text("SELECT * FROM children WHERE id=:id AND org_id=:org"),
                             {"id": child_id, "org": user.org_id}).mappings().one_or_none(), "children")
    scope._checked(user, row, row is not None, "child", child_id)
    _roster_classroom(connection, user, row["classroom_id"])
    return row


# 코드 해시는 초대 코드 확인에서만 조회해요.
INVITE_COLUMNS = "id,org_id,kind,phone,child_id,relation,expires_at,created_by,used_by_account,used_at,revoked_at,created_at"


def create(user, body):
    with transaction() as connection:
        rules.check_inviter(user, body.kind)
        _phone_lock(connection, f"invite:{user.org_id}:" + index_value(body.phone, "invites.phone"))
        if body.child_id:
            _child(connection, user, body.child_id)
        row, code = rules.new_invite(user, body)
        sms.send(row["phone"], SIGNUP_INVITE_MESSAGE.format(code=code))
        old_ids = connection.scalars(text("""
            UPDATE invites SET revoked_at=:at WHERE org_id=:org AND phone_index=:phone AND kind=:kind
                AND child_id IS NOT DISTINCT FROM CAST(:child_id AS uuid)
                AND used_at IS NULL AND revoked_at IS NULL AND expires_at>:at RETURNING id
        """), {"org": user.org_id, "phone": index_value(body.phone, "invites.phone"), "kind": body.kind, "child_id": body.child_id,
               "at": signup.now()}).all()
        for old_id in old_ids:
            _event(connection, user.org_id, user.id, "invite_revoked", invite_id=old_id)
        connection.execute(text("""
            INSERT INTO invites(id,org_id,kind,phone,phone_index,child_id,relation,code_hash,expires_at,created_by,created_at)
            VALUES (:id,:org_id,:kind,:phone,:phone_index,:child_id,:relation,:code_hash,:expires_at,:created_by,:created_at)
        """), write_row(row, "invites"))
        _event(connection, user.org_id, user.id, "invite_created", invite_id=row["id"], kind=row["kind"])
        return row, code


def listing(user):
    with transaction() as connection:
        return read_rows(connection.execute(text(f"""
            SELECT {INVITE_COLUMNS} FROM invites WHERE org_id=:org AND (:director OR created_by=:user) ORDER BY created_at DESC,id DESC
        """), {"org": user.org_id, "director": user.role == "director", "user": user.id}).mappings(), "invites")


def revoke(user, invite_id):
    with transaction() as connection:
        row = connection.execute(text("""
            SELECT id,org_id,used_at,revoked_at FROM invites WHERE id=:id AND org_id=:org AND (:director OR created_by=:user) FOR UPDATE
        """), {"id": invite_id, "org": user.org_id, "director": user.role == "director", "user": user.id}).mappings().one_or_none()
        scope._checked(user, row, row is not None, "invite", invite_id)
        if row["used_at"]:
            raise ApiError(409, "INVITE_USED", "이미 사용한 초대예요.")
        if row["revoked_at"] is None:
            connection.execute(text("UPDATE invites SET revoked_at=:at WHERE id=:id"), {"id": invite_id, "at": signup.now()})
            _event(connection, user.org_id, user.id, "invite_revoked", invite_id=invite_id)


def _membership(connection, account, org_id, role):
    return connection.scalar(text("""
        INSERT INTO users(account_id,org_id,role,display_name) VALUES (:account,:org,:role,:name)
        ON CONFLICT (account_id,org_id,role) DO UPDATE SET is_active=true,
            token_version=users.token_version + CASE WHEN users.is_active THEN 0 ELSE 1 END,
            display_name=CASE WHEN users.is_active THEN users.display_name ELSE excluded.display_name END
        RETURNING id
    """), {"account": account.id, "org": org_id, "role": role, "name": encrypt(account.display_name, field="users.display_name")})


def _used(connection, invite, account_id, member_id):
    connection.execute(text("UPDATE invites SET used_at=:at,used_by_account=:account WHERE id=:id"),
                       {"id": invite["id"], "at": signup.now(), "account": account_id})
    _event(connection, invite["org_id"], member_id, "invite_used", invite_id=invite["id"])


def _view(connection, request_id):
    return read_row(dict(connection.execute(text("""
        SELECT j.*,c.display_name AS child_name,c.classroom_id,a.display_name FROM join_requests j
        JOIN children c ON (c.id,c.org_id)=(j.child_id,j.org_id) JOIN accounts a ON a.id=j.account_id WHERE j.id=:id
    """), {"id": request_id}).mappings().one()), child_name="children.display_name", display_name="accounts.display_name")


def _notify(connection, row, child):
    recipients = connection.scalars(text("""
        SELECT s.user_id FROM classroom_staff s JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
        WHERE s.org_id=:org AND s.classroom_id=:class AND s.is_homeroom AND u.is_active AND u.role='teacher'
          AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
    """), {"org": row["org_id"], "class": child["classroom_id"], "today": datetime.now(KST).date()}).all()
    if not recipients:
        recipients = connection.scalars(text("SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active"),
                                         {"org": row["org_id"]}).all()
    event = _event(connection, row["org_id"], None, "join_requested", join_request_id=row["id"], child_id=child["id"])
    for recipient in recipients:
        enqueue(connection, event, None, recipient, "join_requested", body=f"{child['display_name']} 보호자 연결 요청이 왔어요.")


def join(account, body):
    error, result = None, None
    with transaction() as connection:
        saved = vars(_locked_account(connection, account.id))
        if not saved["is_active"] or saved["phone"] != account.phone:
            raise ApiError(401, "UNAUTHENTICATED")
        failures = rules.recent_failures(saved["join_failures"])
        error = rules.rate_error(failures)
        if error:
            raise error
        invite = read_row(connection.execute(text(f"SELECT {INVITE_COLUMNS} FROM invites WHERE code_hash=:code FOR UPDATE"),
                    {"code": signup.hash_code(body.code, purpose="invite")}).mappings().one_or_none(), "invites")
        child = read_row(connection.execute(text("SELECT * FROM children WHERE id=:id AND org_id=:org FOR UPDATE"),
                    {"id": invite["child_id"], "org": invite["org_id"]}).mappings().one_or_none() if invite else None, "children")
        requested = connection.scalar(text("SELECT EXISTS(SELECT 1 FROM join_requests WHERE invite_id=:id)"),
                                      {"id": invite["id"]}) if invite else False
        error = rules.join_error(invite, account, body.child_birth_date, child["birth_date"] if child else None, requested)
        if error:
            failures.append(signup.now())
            error = rules.rate_error(failures) or error
            if error.code == "INVITE_INVALID" and invite and invite["expires_at"] <= signup.now():
                access_log.mark(result="expired")
        elif invite["kind"] == "teacher":
            member_id = _membership(connection, account, invite["org_id"], "teacher")
            _used(connection, invite, account.id, member_id)
            result = member_id, None
        else:
            row = connection.execute(text("""
                INSERT INTO join_requests(org_id,invite_id,account_id,child_id,relation)
                VALUES (:org,:invite,:account,:child,:relation) RETURNING *
            """), {"org": invite["org_id"], "invite": invite["id"], "account": account.id,
                   "child": invite["child_id"], "relation": invite["relation"]}).mappings().one()
            _notify(connection, row, child)
            result = None, _view(connection, row["id"])
        connection.execute(text("UPDATE accounts SET join_failures=:failures WHERE id=:id"),
                           {"id": account.id, "failures": failures})
    # 확인 실패도 커밋한 뒤 응답해서 다음 프로세스가 같은 횟수를 읽게 해요.
    if error:
        raise error
    return result


def requests(user):
    with transaction() as connection:
        ids = connection.scalars(text("""
            SELECT j.id FROM join_requests j JOIN children c ON (c.id,c.org_id)=(j.child_id,j.org_id)
            WHERE j.org_id=:org AND j.status='pending' AND (:director OR EXISTS(
                SELECT 1 FROM classroom_staff s WHERE s.org_id=:org AND s.classroom_id=c.classroom_id
                AND s.user_id=:user AND s.is_homeroom AND (s.valid_from IS NULL OR s.valid_from<=:today)
                AND (s.valid_to IS NULL OR s.valid_to>=:today))) ORDER BY j.created_at,j.id
        """), {"org": user.org_id, "user": user.id, "director": user.role == "director", "today": datetime.now(KST).date()})
        return [_view(connection, request_id) for request_id in ids]


def decide(user, request_id, approve):
    with transaction() as connection:
        found = connection.execute(text("SELECT * FROM join_requests WHERE id=:id AND org_id=:org"),
                                   {"id": request_id, "org": user.org_id}).mappings().one_or_none()
        scope._checked(user, found, found is not None, "join_request", request_id)
        account = vars(_account(connection, "id=:id", {"id": found["account_id"]}, lock=True))
        invite = read_row(connection.execute(text(f"SELECT {INVITE_COLUMNS} FROM invites WHERE id=:id FOR UPDATE"),
                                    {"id": found["invite_id"]}).mappings().one(), "invites")
        connection.execute(text("SELECT id FROM children WHERE id=:id AND org_id=:org FOR UPDATE"),
                           {"id": found["child_id"], "org": user.org_id})
        child = _child(connection, user, found["child_id"])
        row = connection.execute(text("SELECT * FROM join_requests WHERE id=:id FOR UPDATE"),
                                 {"id": request_id}).mappings().one()
        rules.check_decision(row, invite, approve)
        if approve:
            if not account["is_active"] or account["phone"] != invite["phone"]:
                raise ApiError(409, "ACCOUNT_INACTIVE", "가입자 정보를 다시 확인해 주세요.")
            member_id = _membership(connection, SimpleNamespace(**account), row["org_id"], "parent")
            connection.execute(text("""
                INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:child,:org,:user,:relation)
                ON CONFLICT (child_id,user_id) DO UPDATE SET relation=excluded.relation
            """), {"child": child["id"], "org": row["org_id"], "user": member_id, "relation": row["relation"]})
            _used(connection, invite, account["id"], member_id)
        connection.execute(text("UPDATE join_requests SET status=:status,decided_by=:user,decided_at=:at WHERE id=:id"),
                           {"id": request_id, "status": "approved" if approve else "rejected", "user": user.id, "at": signup.now()})
        _event(connection, user.org_id, user.id, "join_approved" if approve else "join_rejected", join_request_id=request_id)
        return _view(connection, request_id)
