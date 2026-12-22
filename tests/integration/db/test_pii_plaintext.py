"""E1 표지·흐름과 DB 전체/덤프 검사. 후속 갈래는 함수와 표지 목록을 넓혀요."""

import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import db, users
from app.core.auth import issue_token
from app.core.pii_fields import FIELDS, write_row
from app.mock import seed

BASE = "/api/v1"
MARKERS = ("평문검사-홍길동", "평문검사-원아", "평문검사-인계자", "010-0000-4321", "01000004321", "2021-02-17",
           "평문검사-카카오", "평문검사-늦은인계자")
# 닫는 PR: E2b 본문·구조·이력. 보호를 마치면 해당 줄을 지워야 시험이 통과한다.
PENDING_COPIES = {
    "notifications.body": {1: 1},  # 닫는 PR: E2b 본문 — 아이 이름 1행
    "requests.care_detail": {2: 1, 7: 1},  # 닫는 PR: E2b 구조 — 처음·늦은 인계자 각 1행
    "events.detail": {2: 2},  # 닫는 PR: E2b 이력 — 확인·경고 snapshot 2행
    "daily_notes.content": {2: 1, 7: 1},  # 닫는 PR: E2b · 구조 — 초안·늦은 요청 각 1행
    "daily_notes.ai_original": {2: 1},  # 닫는 PR: E2b · 구조 — 초안 인계자 1행
    "daily_notes.open_checks": {7: 1},  # 닫는 PR: E2b · 구조 — 늦은 요청 확인 1행
}


def run_e1_flow(client, engine):
    from app.core.account_auth import issue_account_token, issue_kakao_link_token
    from app.modules.accounts import accounts

    def post(path, payload=None, headers=None, status=200):
        response = client.post(BASE + path, json=payload, headers=headers)
        assert response.status_code == status, response.text
        return response.json()

    with engine.begin() as connection:
        connection.execute(text("UPDATE children SET display_name=:display_name,birth_date=:birth_date WHERE id=:id"),
                           {**write_row({"display_name": MARKERS[1], "birth_date": MARKERS[5]}, "children"), "id": seed.CHILD})
    teacher = {"Authorization": "Bearer " + issue_token(users.get_member(seed.TEACHER))}
    sent = post("/auth/phone/start", {"phone": MARKERS[3]}, status=202)
    verified = post("/auth/phone/verify", {"phone": MARKERS[4], "code": sent["dev_code"]})
    registered = post("/auth/signup", {"phone_token": verified["phone_token"], "display_name": MARKERS[0],
                                      "password": "[TEST] pii-password"}, status=201)
    account = accounts.by_phone(MARKERS[4])
    auth = {"Authorization": "Bearer " + issue_account_token(account)}
    assert registered["account"]["display_name"] == MARKERS[0]
    linked = client.post(BASE + "/me/kakao", headers=auth, json={
        "kakao_link_token": issue_kakao_link_token(kakao_id=MARKERS[6], nickname="[TEST] 카카오")})
    assert linked.status_code == 204, linked.text
    assert accounts.by_kakao(MARKERS[6]).id == account.id
    invitation = post("/invites", {"kind": "guardian", "phone": MARKERS[3], "child_id": str(seed.CHILD),
                                   "relation": "mother"}, teacher, 201)
    joined = post("/signup/join", {"code": invitation["dev_code"], "child_birth_date": MARKERS[5]}, auth, 202)
    post(f"/join-requests/{joined['join_request']['id']}/approve", headers=teacher)
    member = accounts.memberships(account.id)[0]
    parent = {"Authorization": "Bearer " + issue_token(users.get_member(member["user_id"]))}
    consent = client.get(BASE + "/consents", headers=parent).json()
    post("/consents", {"items": [item["item"] for item in consent["items"]],
                       "terms_version": consent["terms_version"]}, parent)
    created = post("/requests", {"client_request_id": str(uuid4()), "type": "pickup", "child_id": str(seed.CHILD),
                                "body": "[TEST] 귀가 인계 확인", "pickup_name": MARKERS[2],
                                "pickup_relation": "이모"}, parent, 202)
    rid = created["request"]["id"]
    confirmed = post(f"/requests/{rid}/care-decisions", {"version": 1, "decision": "confirm"}, teacher)
    assert confirmed["care"]["pickup_name"] == MARKERS[2]
    post(f"/requests/{rid}/care-decisions", {"version": 1, "decision": "confirm"}, teacher)
    from app.core.signup import now
    from app.core.schedule import KST
    day = now().astimezone(KST).date().isoformat()
    post("/daily-notes/drafts", {"classroom_id": str(seed.CLASS_STAR), "note_date": day,
                                "activities": "[TEST] 놀이", "supplies": "수건"}, teacher, 202)
    late = post("/requests", {"client_request_id": str(uuid4()), "type": "pickup", "child_id": str(seed.CHILD),
                              "body": "[TEST] 늦은 귀가 요청", "pickup_name": MARKERS[7],
                              "pickup_relation": "고모"}, parent, 202)
    listed = client.get(BASE + "/daily-notes", headers=teacher,
                        params={"date": day, "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    note = next(item for item in listed if item["child_id"] == str(seed.CHILD))
    assert any(MARKERS[2] in item["value"] for item in note["content"]["items"])
    assert any(MARKERS[7] in item["value"] for item in note["content"]["items"])
    assert any(check.get("request_id") == late["request"]["id"] and MARKERS[7] in check["sentence"]
               for check in note["open_checks"])
    return rid


def scan_database(connection, markers=MARKERS, *, by_marker=False):
    quote = connection.dialect.identifier_preparer.quote_identifier
    hits = {}
    columns = connection.execute(text("""SELECT c.table_name,c.column_name FROM information_schema.columns c
        JOIN information_schema.tables t USING(table_catalog,table_schema,table_name)
        WHERE c.table_schema='public' AND t.table_type='BASE TABLE'
          AND c.udt_name IN ('text','varchar','bpchar','json','jsonb','_text','_varchar','date')
        ORDER BY c.table_name,c.ordinal_position"""))
    for table, column in columns:
        if by_marker:
            counts = connection.execute(text("SELECT " + ",".join(
                f"count(*) FILTER (WHERE strpos({quote(column)}::text,:m{i})>0)" for i in range(len(markers)))
                + f" FROM {quote(table)}"), {f"m{i}": marker for i, marker in enumerate(markers)}).one()
            if any(counts):
                hits[f"{table}.{column}"] = {i: count for i, count in enumerate(counts) if count}
            continue
        count = connection.scalar(text(f"SELECT count(*) FROM {quote(table)} WHERE " + " OR ".join(
            f"strpos({quote(column)}::text,:m{i})>0" for i in range(len(markers)))),
            {f"m{i}": marker for i, marker in enumerate(markers)})
        if count:
            hits[f"{table}.{column}"] = count
    return hits


def dump_database():
    url = db.database_url()
    container = os.getenv("TEST_DB_CONTAINER")
    args = ["docker", "exec", container, "pg_dump", "-U", "yuchion", "-d", "yuchion_test"] if container else ["pg_dump"]
    result = subprocess.run([*args, "--data-only", "--no-owner", "--no-privileges"], check=True,
        capture_output=True, env={**os.environ, "PGHOST": url.host or "localhost", "PGPORT": str(url.port or 5432),
                                  "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database or ""})
    return result.stdout


@pytest.fixture
def e1_flow(db_client, seeded_db, monkeypatch):
    from app import backend
    from app.modules.accounts import accounts, invites
    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "invites", invites)
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM accounts"))
        connection.execute(text("DELETE FROM phone_verifications"))
    return seeded_db, run_e1_flow(db_client, seeded_db)


def test_e1_ssot_fields_have_no_marker(e1_flow):
    engine, rid = e1_flow
    with engine.connect() as connection:
        hits = scan_database(connection)
        assert not {f.name: hits[f.name] for f in FIELDS if f.name in hits}
        keys = list(connection.scalars(text("SELECT dedupe_key FROM notifications WHERE request_id=:id "
                                            "AND dedupe_key LIKE 'unregistered_pickup:%'"), {"id": rid}))
        assert len(keys) == 1 and keys[0].startswith("unregistered_pickup:h1:")


def test_e1_flow_has_no_plaintext_in_any_table_or_dump(e1_flow):
    engine, _ = e1_flow
    with engine.connect() as connection:
        hits = scan_database(connection, by_marker=True)
    dump = dump_database()
    dump_hits = {i: dump.count(marker.encode()) for i, marker in enumerate(MARKERS) if marker.encode() in dump}
    assert_pending_copies(hits, dump_hits)


def assert_pending_copies(hits, dump_hits):
    # 목록 밖의 위치·표지·추가 행과 이미 닫힌 목록 줄 모두 실패한다.
    assert hits == PENDING_COPIES, {"database_columns": hits, "pending_copies": PENDING_COPIES}
    expected_dump = {}
    for counts in PENDING_COPIES.values():
        for marker, count in counts.items():
            expected_dump[marker] = expected_dump.get(marker, 0) + count
    assert dump_hits == expected_dump, {"dump_marker_counts": dump_hits, "expected": expected_dump}


def test_pending_copy_ratchet_rejects_new_and_removed_leaks(monkeypatch):
    # 합성 목록으로 검사해 E2b가 실제 목록을 비워도 이 시험은 유지된다.
    pending, expected_dump = {"example.body": {1: 1}}, {1: 1}
    monkeypatch.setattr(sys.modules[__name__], "PENDING_COPIES", pending)
    assert_pending_copies(pending, expected_dump)
    for hits, dump in [({**pending, "accounts.display_name": {0: 1}}, expected_dump),
                       ({}, expected_dump), ({"example.body": {1: 2}}, expected_dump),
                       ({"example.body": {0: 1}}, expected_dump),
                       (pending, {**expected_dump, 0: 1}), (pending, {})]:
        with pytest.raises(AssertionError):
            assert_pending_copies(hits, dump)
    monkeypatch.setattr(sys.modules[__name__], "PENDING_COPIES", {})
    assert_pending_copies({}, {})
