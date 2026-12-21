"""연락처 저장·검색·인증 경계와 기존 가입 응답을 검사해요."""

from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from app import backend
from app.core import field_crypto, users
from app.core.account_auth import issue_account_token
from app.core.auth import issue_token
from app.core.errors import ApiError
from app.core.pii_fields import FIELDS, index_value
from app.mock import seed
from app.modules.accounts import accounts, invites

BASE = "/api/v1"
PHONE = "01088881234"
PASSWORD = "[TEST] password"
CONTACTS = tuple(f for f in FIELDS if f.index_column and not f.index_only)


pytestmark = pytest.mark.usefixtures("pii_migration_vectors")


@pytest.fixture
def contacts_db(seeded_db):
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM accounts"))
        connection.execute(text("DELETE FROM phone_verifications"))
    return seeded_db


@pytest.fixture
def client(contacts_db, monkeypatch):
    from app.main import app
    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "invites", invites)
    return TestClient(app)


def test_phone_formats_challenge_login_and_duplicates(client, contacts_db):
    sent = client.post(BASE + "/auth/phone/start", json={"phone": "010-8888-1234"})
    assert sent.status_code == 202, sent.text
    verified = client.post(BASE + "/auth/phone/verify", json={"phone": PHONE, "code": sent.json()["dev_code"]})
    assert verified.status_code == 200, verified.text
    registered = client.post(BASE + "/auth/signup", json={"phone_token": verified.json()["phone_token"],
                              "display_name": "[가상] 연락처 가입자", "password": PASSWORD})
    assert registered.status_code == 201, registered.text
    expected = registered.json()["account"]
    assert expected == {"id": expected["id"], "phone": PHONE, "display_name": "[가상] 연락처 가입자"}
    for phone in (PHONE, "010-8888-1234", "(010) 8888 1234"):
        logged = client.post(BASE + "/auth/login", json={"login_id": phone, "password": PASSWORD})
        assert logged.status_code == 200, logged.text
        assert logged.json()["account"] == expected
        assert accounts.by_phone(phone).id == accounts.by_phone(PHONE).id
    duplicate = client.post(BASE + "/auth/signup", json={"phone_token": verified.json()["phone_token"],
                             "display_name": "[가상] 중복", "password": PASSWORD})
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "PHONE_TAKEN"
    with contacts_db.connect() as connection:
        for spec in CONTACTS:
            for row in connection.execute(text(f'SELECT "{spec.column}","{spec.index_column}" FROM "{spec.table}"')).mappings():
                token = row[spec.column]
                assert token is None or (token.startswith("enc:v1:") and PHONE not in token)
                plain = field_crypto.decrypt(token, field=spec.name)
                assert row[spec.index_column] == index_value(plain, spec.name)


def test_invite_formats_reissue_join_and_listing(client, contacts_db):
    person = accounts.create_account("010-8888-1234", "[가상] 인계 보호자", users.hash_password(PASSWORD), None)
    teacher = {"Authorization": "Bearer " + issue_token(users.get_member(seed.TEACHER))}
    payload = {"kind": "guardian", "phone": "010-8888-1234", "child_id": str(seed.CHILD), "relation": "mother"}
    first = client.post(BASE + "/invites", json=payload, headers=teacher)
    second = client.post(BASE + "/invites", json={**payload, "phone": PHONE}, headers=teacher)
    assert first.status_code == second.status_code == 201
    assert accounts.pending_invites("010-8888-1234") == 1
    listed = client.get(BASE + "/invites", headers=teacher)
    assert listed.status_code == 200, listed.text
    assert all(row["phone"] == PHONE for row in listed.json()["items"])
    auth = {"Authorization": "Bearer " + issue_account_token(person)}
    accepted = client.post(BASE + "/signup/join", json={"code": second.json()["dev_code"],
        "child_birth_date": seed.CHILDREN[0]["birth_date"].isoformat()}, headers=auth)
    assert accepted.status_code == 202, accepted.text
    request = accepted.json()["join_request"]
    approved = client.post(BASE + f"/join-requests/{request['id']}/approve", headers=teacher)
    assert approved.status_code == 200, approved.text
    assert accounts.memberships(person.id)[0]["role"] == "parent"
    with contacts_db.connect() as connection:
        raw = connection.execute(text("SELECT phone,phone_index FROM invites WHERE id=:id"),
                                 {"id": second.json()["invite"]["id"]}).mappings().one()
        assert raw["phone"] != PHONE and raw["phone_index"] == index_value(PHONE, "invites.phone")
        assert raw["phone_index"] != index_value(PHONE, "accounts.phone")


def test_kakao_encryption_exact_matching_link_unlink_and_reuse(contacts_db):
    hashed = users.hash_password(PASSWORD)
    one = accounts.create_account(PHONE, "[가상] 카카오", hashed, "CaseSensitive")
    two = accounts.create_account("01088881235", "[가상] 다른 사람", hashed, "casesensitive")
    assert accounts.by_kakao("CaseSensitive").id == one.id
    assert accounts.by_kakao("casesensitive").id == two.id
    assert accounts.by_kakao(" CaseSensitive") is None
    with pytest.raises(ApiError) as error:
        accounts.link_kakao(two.id, "CaseSensitive")
    assert error.value.code == "KAKAO_TAKEN"
    accounts.unlink_kakao(one.id)
    assert accounts.by_kakao("CaseSensitive") is None
    accounts.link_kakao(two.id, "CaseSensitive")
    accounts.withdraw(one.id, PASSWORD)
    replacement = accounts.create_account("010-8888-1234", "[가상] 재가입", hashed, None)
    assert replacement.id != one.id
    assert accounts.by_phone(PHONE).id == replacement.id
    with contacts_db.connect() as connection:
        raw = connection.execute(text("SELECT phone,phone_index,kakao_id,kakao_id_index FROM accounts WHERE id=:id"),
                                 {"id": one.id}).one()
        assert tuple(raw) == (None, None, None, None)
        token = connection.scalar(text("SELECT kakao_id FROM accounts WHERE id=:id"), {"id": two.id})
        assert "CaseSensitive" not in token
        assert field_crypto.decrypt(token, field="accounts.kakao_id") == "CaseSensitive"


def test_profile_reads_exclude_credentials_and_authentication_still_works(contacts_db):
    person = accounts.create_account(PHONE, "[가상] 인증 경계", users.hash_password(PASSWORD), None)
    statements = []
    def record(conn, cursor, statement, parameters, context, many):
        statements.append(statement)
    event.listen(contacts_db, "before_cursor_execute", record)
    try:
        member = users.get_member(seed.TEACHER)
        profile = accounts.get_profile(person.id)
        invites.listing(member)
    finally:
        event.remove(contacts_db, "before_cursor_execute", record)
    assert member.login_id is None and member.password_hash is None and profile.password_hash is None
    assert not any(word in " ".join(statements) for word in ("login_id", "password_hash", "code_hash", "SELECT *"))
    assert users.authenticate("teacher01", seed.DEMO_PASSWORD).id == seed.TEACHER
    assert users.password_matches(accounts.by_phone(PHONE).password_hash, PASSWORD)


def test_contact_constraints_and_failed_phone_attempts_remain(contacts_db):
    accounts.create_account(PHONE, "[가상] 검증", "[TEST] hash", None)
    code = accounts.start_phone("010-8888-1234")
    for _ in range(5):
        with pytest.raises(ApiError):
            accounts.verify_phone(PHONE, "wrong")
    with pytest.raises(ApiError) as error:
        accounts.verify_phone("010-8888-1234", code)
    assert error.value.code == "LOCKED"
    with contacts_db.begin() as connection:
        for sql in ("UPDATE accounts SET phone='01088881234'", "UPDATE accounts SET phone_index=NULL",
                    "UPDATE accounts SET phone_index='bad'"):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text(sql))


def test_contact_migration_batches_round_trip_and_nulls(contacts_db, alembic_config):
    command.downgrade(alembic_config, "0050")
    with contacts_db.begin() as connection:
        connection.execute(text("""INSERT INTO accounts(id,phone,display_name,password_hash,kakao_id)
            VALUES (:id,:phone,:name,'[TEST] hash',:kakao)"""), [
                {"id": uuid4(), "phone": f"0107777{i:04}",
                 "name": field_crypto.encrypt("[가상] 이전", field="accounts.display_name"),
                 "kakao": f"[TEST] Case-{i}" if i % 2 else None} for i in range(501)])
        before = [tuple(row) for row in connection.execute(text("SELECT id,phone,kakao_id FROM accounts ORDER BY id"))]
        phones = [tuple(row) for row in connection.execute(text("SELECT id,phone FROM invites ORDER BY id"))]
    command.upgrade(alembic_config, "head")
    with contacts_db.connect() as connection:
        for spec in CONTACTS:
            rows = connection.execute(text(f'SELECT "{spec.column}","{spec.index_column}" FROM "{spec.table}"')).mappings()
            for row in rows:
                value = field_crypto.decrypt(row[spec.column], field=spec.name)
                assert row[spec.index_column] == index_value(value, spec.name)
    command.downgrade(alembic_config, "0050")
    with contacts_db.connect() as connection:
        assert [tuple(row) for row in connection.execute(text("SELECT id,phone,kakao_id FROM accounts ORDER BY id"))] == before
        assert [tuple(row) for row in connection.execute(text("SELECT id,phone FROM invites ORDER BY id"))] == phones
    command.upgrade(alembic_config, "head")


@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
@pytest.mark.parametrize("missing", ["PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"])
def test_contact_migration_requires_each_key(contacts_db, alembic_config, monkeypatch, direction, missing):
    if direction == "upgrade":
        command.downgrade(alembic_config, "0050")
    with monkeypatch.context() as patch:
        patch.delenv(missing)
        field_crypto.reset_keyring()
        try:
            with pytest.raises(RuntimeError, match="PII_KEYS"):
                (command.upgrade if direction == "upgrade" else command.downgrade)(
                    alembic_config, "0051" if direction == "upgrade" else "0050")
        finally:
            field_crypto.reset_keyring()
    with contacts_db.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
            "0050" if direction == "upgrade" else "0060")
    command.upgrade(alembic_config, "head")
