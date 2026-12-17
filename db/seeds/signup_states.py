"""QA 원마다 가입·초대·연결 요청의 중간 상태를 넣어요. 되돌릴 때마다 그날 기준으로 다시 생겨요.

값 목록(번호·코드·아이)은 data/fixtures/org_directory/README.md 표와 같아요.
"""

from datetime import timedelta
from uuid import uuid5

from sqlalchemy import text

from sqlalchemy.exc import IntegrityError

from db.seeds.pii import contact_values, contacts_schema, name_value, phone_lookup
from app.core import signup
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from app.modules.accounts.invites import _event, _notify

# (자리, 초대 종류, 아이, 관계, 코드 끝 네 글자, 초대한 지 며칠, 계정 이름, 상태)
PEOPLE = (
    (1, "teacher", None, None, "TCHR", 1, None, "invited"),
    (2, "guardian", "가온", "mother", "MAMA", 1, None, "invited"),
    (3, "guardian", "나래", "father", "PAPA", 2, "[가상] 나래 아버지", "invited"),
    (4, "guardian", "다온", "grandparent", "LATE", 10, None, "invited"),
    (5, "teacher", None, None, "CNCL", 2, None, "revoked"),
    (6, "guardian", "라온", "mother", "PEN2", 1, "[가상] 라온 어머니", "pending"),
    (7, "guardian", "마루", "father", "PEN3", 2, "[가상] 마루 아버지", "pending"),
    (8, "guardian", "별하", "other", "REJT", 4, "[가상] 별하 이모", "rejected"),
    (9, "guardian", "새봄", "mother", "APPR", 5, "[가상] 새봄 어머니", "approved"),
    (10, "teacher", None, None, "DUAL", 6, "[가상] 두 소속 선생님", "joined"),
)
KAKAO_ONLY, WITHDRAWN = 11, 12


def number(tag):
    return next(i for i, org in enumerate(QA_ORGS, start=1) if org["tag"] == tag)


def phone(tag, slot):
    return f"0100000{number(tag):02d}{slot:02d}"


def code(tag, label):
    return "QA" + signup.INVITE_ALPHABET[0] + signup.INVITE_ALPHABET[number(tag)] + label


def kakao_id(tag):
    return f"qa-{tag}-kakao"


def seed_signup_states(connection, org, password):
    tag, at = org["tag"], signup.now()
    encrypted = contacts_schema(connection)
    org_id = qa_id(tag, seed.ORG)
    director = qa_id(tag, next(u["id"] for u in seed.USERS if u["role"] == "director"))
    children = {c["display_name"]: c for c in seed.CHILDREN}

    def new_id(*parts):
        return qa_id(tag, uuid5(seed.ORG, "signup:" + ":".join(map(str, parts))))

    def account(slot, name, *, password_hash=password, kakao=None, active=True, days=7):
        from db.seeds.qa_orgs import remove_signup_orphans
        account_id, number_ = new_id("account", slot), phone(tag, slot)
        phone_column, phone_key = phone_lookup(connection, number_, "accounts")
        # 탈퇴 뒤 같은 번호로 새로 가입하고 어디에도 들어가지 않은 계정은 비워 자리를 돌려놓아요.
        remove_signup_orphans(connection, connection.scalars(text(
            f"SELECT id FROM accounts WHERE {phone_column}=:phone AND id<>:id"), {"phone": phone_key, "id": account_id}).all())
        connection.execute(text(f"""
            INSERT INTO accounts(id,phone,phone_verified_at,display_name,password_hash,kakao_id,is_active,created_at,deleted_at{",phone_index,kakao_id_index" if encrypted else ""})
            VALUES (:id,:phone,:verified,:name,:password,:kakao_id,:active,:created,:deleted{",:phone_index,:kakao_id_index" if encrypted else ""})
            ON CONFLICT (id) DO UPDATE SET phone=excluded.phone,phone_verified_at=excluded.phone_verified_at,
                display_name=excluded.display_name,password_hash=excluded.password_hash,kakao_id=excluded.kakao_id,
                is_active=excluded.is_active,deleted_at=excluded.deleted_at,join_failures='{{}}',
                token_version=accounts.token_version+1
                {",phone_index=excluded.phone_index,kakao_id_index=excluded.kakao_id_index" if encrypted else ""}
        """), contact_values(connection, {"id": account_id, "phone": number_ if active else None, "verified": at - timedelta(days=days) if active else None,
               "name": name_value(connection, name, "accounts.display_name"), "password": password_hash if active else None, "kakao_id": kakao, "active": active,
               "created": at - timedelta(days=days), "deleted": None if active else at - timedelta(days=days - 2)}, "accounts"))
        return account_id

    def member(account_id, name, role, *, org=org_id, key="member", active=True):
        return connection.scalar(text("""
            INSERT INTO users(id,account_id,org_id,role,display_name,is_active) VALUES (:id,:account,:org,:role,:name,:active)
            ON CONFLICT (account_id,org_id,role) DO UPDATE SET is_active=excluded.is_active RETURNING id
        """), {"id": new_id(key, account_id), "account": account_id, "org": org, "role": role, "name": name_value(connection, name, "users.display_name"), "active": active})

    def person(slot, kind, child_name, relation, label, days, name, state):
        child = children[child_name] if child_name else None
        child_id = qa_id(tag, child["id"]) if child else None
        inviter = director
        if child:
            inviter = connection.scalar(text("""SELECT user_id FROM classroom_staff WHERE org_id=:org AND classroom_id=:class
                AND is_homeroom ORDER BY user_id LIMIT 1"""), {"org": org_id, "class": qa_id(tag, child["classroom_id"])})
        account_id = account(slot, name) if name else None
        created = at - timedelta(days=days)
        invite = {"id": new_id("invite", slot), "org": org_id, "kind": kind, "phone": phone(tag, slot), "child": child_id,
                  "relation": relation, "hash": signup.hash_code(code(tag, label), purpose="invite"),
                  "expires": created + timedelta(days=7), "by": inviter, "created": created,
                  "revoked": created + timedelta(days=1) if state == "revoked" else None,
                  "used_by": account_id if state in ("approved", "joined") else None,
                  "used": created + timedelta(days=1) if state in ("approved", "joined") else None}
        connection.execute(text(f"""
            INSERT INTO invites(id,org_id,kind,phone,child_id,relation,code_hash,expires_at,created_by,
                used_by_account,used_at,revoked_at,created_at{",phone_index" if encrypted else ""})
            VALUES (:id,:org,:kind,:phone,:child,:relation,:hash,:expires,:by,:used_by,:used,:revoked,:created{",:phone_index" if encrypted else ""})
        """), contact_values(connection, invite, "invites"))
        _event(connection, org_id, inviter, "invite_created", invite_id=invite["id"], kind=kind)
        if state == "joined":
            # 이 원 선생님이면서 이웃 원 보호자인 계정이에요. 소속 바꾸기를 볼 수 있어요.
            member(account_id, name, "teacher")
            neighbor = member(account_id, name, "parent", org=qa_id(tag, seed.NEIGHBORHOOD_ORG), key="neighbor")
            connection.execute(text("""INSERT INTO child_guardians(child_id,org_id,user_id,relation)
                VALUES (:child,:org,:user,'other') ON CONFLICT DO NOTHING"""),
                {"child": qa_id(tag, seed.NEIGHBORHOOD_CHILD), "org": qa_id(tag, seed.NEIGHBORHOOD_ORG), "user": neighbor})
        if state not in ("pending", "rejected", "approved"):
            return
        decided = None if state == "pending" else created + timedelta(days=1)
        row = dict(connection.execute(text("""
            INSERT INTO join_requests(id,org_id,invite_id,account_id,child_id,relation,status,decided_by,decided_at,created_at)
            VALUES (:id,:org,:invite,:account,:child,:relation,:status,:by,:decided,:created) RETURNING *
        """), {"id": new_id("request", slot), "org": org_id, "invite": invite["id"], "account": account_id,
               "child": child_id, "relation": relation, "status": state, "by": inviter if decided else None,
               "decided": decided, "created": created + timedelta(hours=3)}).mappings().one())
        if state == "pending":
            # 실제 가입 요청과 같은 길로 담임에게 알려요.
            _notify(connection, row, {"id": child_id, "classroom_id": qa_id(tag, child["classroom_id"]),
                                      "display_name": child_name})
            return
        if state == "approved":
            parent = member(account_id, name, "parent")
            connection.execute(text("""INSERT INTO child_guardians(child_id,org_id,user_id,relation)
                VALUES (:child,:org,:user,:relation)"""),
                {"child": child_id, "org": org_id, "user": parent, "relation": relation})
        _event(connection, org_id, inviter, f"join_{state}", join_request_id=row["id"])

    def others():
        account(KAKAO_ONLY, "[가상] 카카오 가입자", password_hash=None, kakao=kakao_id(tag))
        gone = account(WITHDRAWN, "탈퇴한 사용자", active=False)
        _event(connection, org_id, member(gone, "[가상] 탈퇴한 보호자", "parent", active=False), "member_withdrawn")

    for step in (*(lambda p=p: person(*p) for p in PEOPLE), others):
        # 다른 원에서 이미 쓰는 번호·카카오와 겹치면 그 사람만 건너뛰고 되돌리기는 끝까지 가요.
        point = connection.begin_nested()
        try:
            step()
            point.commit()
        except IntegrityError:
            point.rollback()
