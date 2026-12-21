"""이름·생일의 저장 경계와 기존 화면 값, 옛 행의 왕복을 검사해요."""

from db.seeds.pii import seed_text


from datetime import date

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import backend
from app.core import field_crypto, users
from app.core.auth import issue_token
from app.core.pii_fields import pii_text, FIELDS, read_row, read_value
from app.mock import seed
from app.modules.accounts import accounts, invites, onboarding
from app.modules.daily_notes import notes

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')

BASE = "/api/v1"
NAME_FIELDS = [field for field in FIELDS if field.column in ("display_name", "birth_date")]


@pytest.fixture
def client(seeded_db, monkeypatch):
    from app.main import app
    for name, value in (("users", users), ("accounts", accounts), ("invites", invites),
                        ("onboarding", onboarding), ("notes", notes)):
        monkeypatch.setattr(backend, name, value)
    return TestClient(app)


def headers(user_id=seed.DIRECTOR):
    return {"Authorization": "Bearer " + issue_token(users.get_user(user_id))}


def test_seed_names_and_dates_have_no_plaintext(seeded_db):
    with seeded_db.connect() as connection:
        for field in NAME_FIELDS:
            values = connection.scalars(text(f'SELECT "{field.column}" FROM "{field.table}"')).all()
            assert all(value is None or value.startswith("enc:v1:") for value in values)
        row = connection.execute(text("SELECT * FROM children WHERE id=:id"), {"id": seed.CHILD}).mappings().one()
        assert row["display_name"] != seed.CHILDREN[0]["display_name"]
        assert str(seed.CHILDREN[0]["birth_date"]) not in row["birth_date"]
        assert read_row(row, "children")["birth_date"] == seed.CHILDREN[0]["birth_date"]
    assert users.get_user(seed.PARENT).display_name == next(u["display_name"] for u in seed.USERS if u["id"] == seed.PARENT)


def test_classroom_and_me_response_preserve_names_dates_and_sort(client):
    response = client.get(BASE + f"/classrooms/{seed.CLASS_STAR}/children", headers=headers())
    assert response.status_code == 200, response.text
    expected = sorted((c for c in seed.CHILDREN if c["classroom_id"] == seed.CLASS_STAR),
                      key=lambda c: (c["display_name"], c["id"]))
    assert [(c["id"], c["display_name"], c["birth_date"]) for c in response.json()["items"]] == [
        (str(c["id"]), c["display_name"], c["birth_date"].isoformat()) for c in expected]
    me = client.get(BASE + "/me", headers=headers(seed.PARENT))
    assert me.status_code == 200, me.text
    child = next(c for c in me.json()["children"] if c["id"] == str(seed.CHILD))
    assert child["display_name"] == seed.CHILDREN[0]["display_name"]
    assert child["birth_date"] == seed.CHILDREN[0]["birth_date"].isoformat()


def test_register_patch_and_guardian_join_preserve_api(client, seeded_db):
    # The account response and destination membership each use their own table AAD.
    account = accounts.create_account("01044445555", "평문검사-보호자", users.hash_password("test password"), None)
    assert accounts.by_phone(account.phone).display_name == "평문검사-보호자"
    response = client.post(BASE + "/children", headers=headers(), json={
        "classroom_id": str(seed.CLASS_STAR), "display_name": "평문검사-홍길동", "birth_date": "2022-03-04"})
    assert response.status_code == 201, response.text
    child = response.json()["child"]
    assert child["display_name"] == "평문검사-홍길동" and child["birth_date"] == "2022-03-04"
    patched = client.patch(BASE + f"/children/{child['id']}", headers=headers(), json={"display_name": "평문검사-새이름"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["child"] == {**child, "display_name": "평문검사-새이름"}
    sent = client.post(BASE + "/invites", headers=headers(), json={"kind": "guardian", "phone": account.phone,
        "child_id": child["id"], "relation": "mother"})
    assert sent.status_code == 201, sent.text
    from app.core.account_auth import issue_account_token
    auth = {"Authorization": "Bearer " + issue_account_token(account)}
    wrong = client.post(BASE + "/signup/join", headers=auth,
                        json={"code": sent.json()["dev_code"], "child_birth_date": "2022-03-05"})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "BIRTH_DATE_MISMATCH"
    joined = client.post(BASE + "/signup/join", headers=auth,
                         json={"code": sent.json()["dev_code"], "child_birth_date": "2022-03-04"})
    assert joined.status_code == 202, joined.text
    request = joined.json()["join_request"]
    assert request["display_name"] == account.display_name and request["child_name"] == "평문검사-새이름"
    approved = client.post(BASE + f"/join-requests/{request['id']}/approve", headers=headers())
    assert approved.status_code == 200, approved.text
    member = accounts.memberships(account.id)[0]
    assert users.get_user(member["user_id"]).display_name == account.display_name
    with seeded_db.connect() as connection:
        raw = connection.execute(text("SELECT * FROM children WHERE id=:id"), {"id": child["id"]}).mappings().one()
        assert all("평문검사" not in raw[key] and raw[key].startswith("enc:v1:") for key in ("display_name", "birth_date"))
        token = connection.scalar(text("SELECT display_name FROM accounts WHERE id=:id"), {"id": account.id})
        assert field_crypto.decrypt(token, field="accounts.display_name") == account.display_name
        with pytest.raises(Exception):
            field_crypto.decrypt(token, field="users.display_name")


def test_daily_note_batch_and_masking_use_decrypted_names(seeded_db):
    from app.modules.daily_notes.runner import _payload
    from app.modules.documents.answer import other_child_names
    from app.modules.memories.saved_answers import masked
    with seeded_db.begin() as connection:
        entry = connection.execute(seed_text(connection, """INSERT INTO daily_note_inputs
            (org_id,classroom_id,note_date,author_id,activities,supplies,child_memos)
            VALUES (:org,:room,current_date,:teacher,:activities,:supplies,CAST(:_pii_child_memos AS jsonb)) RETURNING *""", reads=('daily_note_inputs.activity_items', 'daily_note_inputs.child_memos', 'daily_note_inputs.activities', 'daily_note_inputs.supplies'), writes={'_pii_child_memos': 'daily_note_inputs.child_memos', 'activities': 'daily_note_inputs.activities', 'supplies': 'daily_note_inputs.supplies'}, defaults={'_pii_child_memos': '[]', 'activities': '놀이', 'supplies': ''}),
            {"org": seed.ORG, "room": seed.CLASS_STAR, "teacher": seed.TEACHER}).mappings().one()
        batch = notes.batch_view(connection, entry["id"], seed.ORG)
        names = [c["display_name"] for c in batch["children"]]
        assert names == sorted(c["display_name"] for c in seed.CHILDREN if c["classroom_id"] == seed.CLASS_STAR)
        payload = _payload(connection, entry)
        assert set(payload["roster_names"]) == set(names)
        others = other_child_names(connection, {"org_id": seed.ORG, "child_id": seed.CHILD})
        assert "하늘" not in others and "바다" in others
        question, answer = masked(seed.ORG, "하늘 이야기"), masked(seed.ORG, "바다 이야기")
        assert "하늘" not in question and "바다" not in answer


def test_daily_note_list_json_is_unchanged(client, seeded_db):
    with seeded_db.begin() as connection:
        entry_id = connection.scalar(seed_text(connection, """INSERT INTO daily_note_inputs
            (org_id,classroom_id,note_date,author_id,activities)
            VALUES (:org,:room,'2030-01-01',:teacher,:activities) RETURNING id""",
            writes={"activities": "daily_note_inputs.activities"}, defaults={"activities": "놀이"}),
            {"org": seed.ORG, "room": seed.CLASS_STAR, "teacher": seed.TEACHER})
        note_id = connection.scalar(seed_text(connection, """INSERT INTO daily_notes(org_id,input_id,child_id,note_date,content)
            VALUES (:org,:input,:child,'2030-01-01',CAST(:_pii_content AS jsonb)) RETURNING id""", writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": []}'}),
            {"org": seed.ORG, "input": entry_id, "child": seed.CHILD})
    response = client.get(BASE + "/daily-notes", headers=headers(seed.TEACHER),
                          params={"date": "2030-01-01", "classroom_id": str(seed.CLASS_STAR)})
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [{"id": str(note_id), "input_id": str(entry_id), "child_id": str(seed.CHILD),
        "note_date": "2030-01-01", "status": "draft", "content": {"items": []}, "open_checks": [],
        "confirmed_at": None, "sent_at": None, "version": 1, "corrected_at": None,
        "supplies_checked_at": None, "replies": [], "photos": []}],
        "total": 1, "page": 1, "size": 20, "pending_medication_count": 0}


def test_names_migration_round_trip_and_missing_keys_fail(seeded_db, alembic_config, monkeypatch):
    command.downgrade(alembic_config, "0049")
    with seeded_db.begin() as connection:
        connection.execute(text("INSERT INTO accounts(phone,display_name,password_hash) VALUES ('01055556666','이전 가입자','hash')"))
        # 500행 경계를 넘겨 마지막 배치와 NULL 생일까지 빠짐없이 왕복하는지 확인해요.
        connection.execute(text("""INSERT INTO children(org_id,classroom_id,display_name,birth_date)
            SELECT :org,:room,'이전 아이 ' || i,CASE WHEN i%7=0 THEN NULL ELSE DATE '2022-03-04' END
            FROM generate_series(1,501) AS i"""), {"org": seed.ORG, "room": seed.CLASS_STAR})
        before = {field.name: connection.execute(text(f'SELECT id,"{field.column}" FROM "{field.table}" ORDER BY id')).all()
                  for field in NAME_FIELDS}
    with monkeypatch.context() as patch:
        for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
            patch.delenv(name, raising=False)
        field_crypto.reset_keyring()
        with pytest.raises(RuntimeError, match="PII_KEYS"):
            command.upgrade(alembic_config, "head")
    field_crypto.reset_keyring()
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as connection:
        for field in NAME_FIELDS:
            values = connection.execute(text(f'SELECT id,"{field.column}" FROM "{field.table}" ORDER BY id')).all()
            assert [(key, read_value(value, field.name)) for key, value in values] == before[field.name]
    with monkeypatch.context() as patch:
        for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
            patch.delenv(name, raising=False)
        field_crypto.reset_keyring()
        with pytest.raises(RuntimeError, match="PII_KEYS"):
            command.downgrade(alembic_config, "0049")
    field_crypto.reset_keyring()
    command.downgrade(alembic_config, "0049")
    with seeded_db.connect() as connection:
        for field in NAME_FIELDS:
            assert connection.execute(text(f'SELECT id,"{field.column}" FROM "{field.table}" ORDER BY id')).all() == before[field.name]
    command.upgrade(alembic_config, "head")


def test_plaintext_reads_fail_and_nullable_dates_remain_null():
    assert read_row({"display_name": None, "birth_date": None}, "children") == {"display_name": None, "birth_date": None}
    with pytest.raises(ValueError, match="암호화되지"):
        read_row({"display_name": "평문"}, "children")
    assert isinstance(read_value(field_crypto.encrypt("2022-03-04", field="children.birth_date"), "children.birth_date"), date)


def test_template_upgrade_uses_supplied_connection(seeded_db, alembic_config, monkeypatch):
    from app.core import db
    def no_global_engine():
        pytest.fail("복제본 밖의 엔진을 쓰면 안 돼요")
    monkeypatch.setattr(db, "get_engine", no_global_engine)
    with seeded_db.begin() as connection:
        alembic_config.attributes["connection"] = connection
        try:
            command.downgrade(alembic_config, "0049")
            connection.execute(text("SET LOCAL DateStyle TO 'SQL, DMY'"))
            command.upgrade(alembic_config, "head")
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0057"
            birthday = connection.scalar(text("SELECT birth_date FROM children WHERE id=:id"), {"id": seed.CHILD})
            assert read_value(birthday, "children.birth_date") == seed.CHILDREN[0]["birth_date"]
            connection.execute(text("SET LOCAL DateStyle TO 'ISO, MDY'"))
            assert users._user(connection.execute(text("SELECT * FROM users WHERE id=:id"),
                               {"id": seed.TEACHER}).mappings().one()).display_name
        finally:
            alembic_config.attributes.pop("connection")
