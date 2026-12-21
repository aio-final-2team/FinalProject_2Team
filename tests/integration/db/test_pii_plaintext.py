"""E1의 전 표/덤프 스캐너를 E2 업무 흐름으로 확장해요."""

import os
import gzip
import io
import json
import logging
from pathlib import Path
import subprocess
import sys
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import db, users, config
from app.core.auth import issue_token
from app.core.pii_fields import FIELDS, write_row
from app.mock import seed

from app.core import field_crypto as crypto
from app.core.db import transaction
from app.core.pii_fields import MEDIA_FIELDS
from tests.integration.db.test_class_photos import photo_env as photo_env
from tests.integration.db.test_pii_media import (
    encrypted_env as encrypted_env,
    test_all_media_writers_downloads_and_denied_reads as run_media_flow,
)


BASE = '/api/v1'
E1_MARKERS = ("평문검사-홍길동", "평문검사-원아", "평문검사-인계자", "010-0000-4321", "01000004321", "2021-02-17",
              "평문검사-카카오", "평문검사-늦은인계자")
E2_MARKERS = ('평문검사-요청본문', '평문검사-인계자', '평문검사-알림장', '평문검사-상담', '평문검사-기억', '평문검사-피드', '평문검사-검색')
MARKERS = E1_MARKERS + E2_MARKERS
PENDING_COPIES = {}  # E2 본문·구조·이력의 잔여는 없어요.


def run_e1_flow(client, engine):
    from app.core.account_auth import issue_account_token, issue_kakao_link_token
    from app.modules.accounts import accounts

    def post(path, payload=None, headers=None, status=200):
        response = client.post(BASE + path, json=payload, headers=headers)
        assert response.status_code == status, response.text
        return response.json()

    with engine.begin() as connection:
        connection.execute(text("UPDATE children SET display_name=:display_name,birth_date=:birth_date WHERE id=:id"),
                           {**write_row({"display_name": E1_MARKERS[1], "birth_date": E1_MARKERS[5]}, "children"), "id": seed.CHILD})
    teacher = {"Authorization": "Bearer " + issue_token(users.get_member(seed.TEACHER))}
    sent = post("/auth/phone/start", {"phone": E1_MARKERS[3]}, status=202)
    verified = post("/auth/phone/verify", {"phone": E1_MARKERS[4], "code": sent["dev_code"]})
    registered = post("/auth/signup", {"phone_token": verified["phone_token"], "display_name": E1_MARKERS[0],
                                      "password": "[TEST] pii-password"}, status=201)
    account = accounts.by_phone(E1_MARKERS[4])
    auth = {"Authorization": "Bearer " + issue_account_token(account)}
    assert registered["account"]["display_name"] == E1_MARKERS[0]
    linked = client.post(BASE + "/me/kakao", headers=auth, json={
        "kakao_link_token": issue_kakao_link_token(kakao_id=E1_MARKERS[6], nickname="[TEST] 카카오")})
    assert linked.status_code == 204, linked.text
    assert accounts.by_kakao(E1_MARKERS[6]).id == account.id
    invitation = post("/invites", {"kind": "guardian", "phone": E1_MARKERS[3], "child_id": str(seed.CHILD),
                                   "relation": "mother"}, teacher, 201)
    joined = post("/signup/join", {"code": invitation["dev_code"], "child_birth_date": E1_MARKERS[5]}, auth, 202)
    post(f"/join-requests/{joined['join_request']['id']}/approve", headers=teacher)
    member = accounts.memberships(account.id)[0]
    parent = {"Authorization": "Bearer " + issue_token(users.get_member(member["user_id"]))}
    consent = client.get(BASE + "/consents", headers=parent).json()
    post("/consents", {"items": [item["item"] for item in consent["items"]],
                       "terms_version": consent["terms_version"]}, parent)
    created = post("/requests", {"client_request_id": str(uuid4()), "type": "pickup", "child_id": str(seed.CHILD),
                                "body": "[TEST] 귀가 인계 확인", "pickup_name": E1_MARKERS[2],
                                "pickup_relation": "이모"}, parent, 202)
    rid = created["request"]["id"]
    confirmed = post(f"/requests/{rid}/care-decisions", {"version": 1, "decision": "confirm"}, teacher)
    assert confirmed["care"]["pickup_name"] == E1_MARKERS[2]
    post(f"/requests/{rid}/care-decisions", {"version": 1, "decision": "confirm"}, teacher)
    from app.core.signup import now
    from app.core.schedule import KST
    day = now().astimezone(KST).date().isoformat()
    post("/daily-notes/drafts", {"classroom_id": str(seed.CLASS_STAR), "note_date": day,
                                "activities": "[TEST] 놀이", "supplies": "수건"}, teacher, 202)
    late = post("/requests", {"client_request_id": str(uuid4()), "type": "pickup", "child_id": str(seed.CHILD),
                              "body": "[TEST] 늦은 귀가 요청", "pickup_name": E1_MARKERS[7],
                              "pickup_relation": "고모"}, parent, 202)
    listed = client.get(BASE + "/daily-notes", headers=teacher,
                        params={"date": day, "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    note = next(item for item in listed if item["child_id"] == str(seed.CHILD))
    assert any(E1_MARKERS[2] in item["value"] for item in note["content"]["items"])
    assert any(E1_MARKERS[7] in item["value"] for item in note["content"]["items"])
    assert any(check.get("request_id") == late["request"]["id"] and E1_MARKERS[7] in check["sentence"]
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



@pytest.mark.parametrize('design', ['a', 'legacy'])
def test_e2_workflows_have_no_pending_copies_in_all_tables_and_dump(db_client, seeded_db, monkeypatch, design):
    from app import backend
    from app.modules.memories import memories
    from app.modules.feed import feed
    from app.modules.consultations import notes
    from db.seeds.consultations import seed_consultations
    from app.core.schedule import KST
    from datetime import datetime
    monkeypatch.setattr(config, 'settings', replace(config.settings, agent_design=design))
    monkeypatch.setattr(backend, 'memories', memories)
    monkeypatch.setattr(backend, 'feed', feed)
    monkeypatch.setattr(backend, 'consultation_notes', notes)
    teacher_user = users.get_user(seed.TEACHER)
    teacher = {'Authorization': 'Bearer '+issue_token(teacher_user)}
    parent = {'Authorization': 'Bearer '+issue_token(users.get_user(seed.PARENT))}
    def post(path, body, auth=teacher, status=200):
        response = db_client.post(BASE+path, headers=auth, json=body)
        assert response.status_code == status, response.text
        return response.json()
    created = post('/requests', {'client_request_id': str(uuid4()), 'type': 'pickup', 'body': E2_MARKERS[0],
                                'child_id': str(seed.CHILD), 'pickup_name': E2_MARKERS[1], 'pickup_relation': '이모'}, parent, 202)
    rid = created['request']['id']
    confirmed = post(f'/requests/{rid}/care-decisions', {'decision': 'confirm', 'version': 1})
    assert confirmed['care']['pickup_name'] == E2_MARKERS[1]
    day = datetime.now(KST).date().isoformat()
    post('/daily-notes/drafts', {'classroom_id': str(seed.CLASS_STAR), 'note_date': day, 'activities': E2_MARKERS[2], 'supplies': E2_MARKERS[2]}, status=202)
    listed = db_client.get(BASE+'/daily-notes', headers=teacher, params={'date': day, 'classroom_id': str(seed.CLASS_STAR)})
    assert listed.status_code == 200 and E2_MARKERS[2] in listed.text
    post('/requests', {'client_request_id': str(uuid4()), 'type': 'pickup', 'body': E2_MARKERS[0],
                      'child_id': str(seed.CHILD), 'pickup_name': E2_MARKERS[1]+'늦음', 'pickup_relation': '고모'}, parent, 202)
    late = db_client.get(BASE+'/daily-notes', headers=teacher, params={'date': day, 'classroom_id': str(seed.CLASS_STAR)})
    assert late.status_code == 200 and E2_MARKERS[1]+'늦음' in late.text
    requests = db_client.get(BASE+'/requests', headers=parent)
    assert requests.status_code == 200 and E2_MARKERS[0] in requests.text
    cards = db_client.get(BASE+'/cards', headers=teacher)
    assert cards.status_code == 200
    with seeded_db.begin() as conn:
        memories.save_tones(conn, teacher_user, {'id': None, 'version': 1}, [{'kind': 'tone', 'content': E2_MARKERS[4]}], [])
        seed_consultations(conn)
        booking = conn.scalar(text("SELECT id FROM consultation_bookings WHERE teacher_id=:id LIMIT 1"), {'id': seed.TEACHER})
    remembered = db_client.get(BASE+'/memories', headers=teacher)
    assert remembered.status_code == 200 and E2_MARKERS[4] in remembered.text
    # 같은 제품 편집 경계로 상담 초안·확정본을 저장하고 기존 HTTP 조회를 확인해요.
    with notes.edit(teacher_user, booking) as box:
        now = datetime.now(KST)
        content = dict(summary=E2_MARKERS[3], parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None)
        box['note'] = dict(id=uuid4(), org_id=seed.ORG, booking_id=booking, created_by=seed.TEACHER,
                           status='confirmed', audio_path=None, content=content, ai_original={'transcript': E2_MARKERS[3], 'content': content},
                           failure_reason=None, created_at=now, updated_at=now, confirmed_at=now, confirmed_by=seed.TEACHER)
    consultation = db_client.get(BASE+f'/consultations/{booking}/note', headers=teacher)
    assert consultation.status_code == 200 and E2_MARKERS[3] in consultation.text
    posted = db_client.post(BASE+f'/classrooms/{seed.CLASS_STAR}/posts', headers=parent, data={'body': E2_MARKERS[5]})
    assert posted.status_code == 201, posted.text
    assert posted.json()['post']['body'] == E2_MARKERS[5]
    from app.modules.documents.documents import store_public
    with seeded_db.begin() as conn:
        store_public(conn, seed.ORG, 'law', '[TEST] 공개자료', 'https://example.com', datetime.now(KST), '[TEST] 본문', E2_MARKERS[6])
    with seeded_db.connect() as conn:
        hits = scan_database(conn, by_marker=True)
        assert hits == PENDING_COPIES, hits
        assert not {f.name: hits[f.name] for f in FIELDS if f.name in hits}
    dump = dump_database()
    expected_dump = {}
    for counts in PENDING_COPIES.values():
        for marker, count in counts.items():
            expected_dump[marker] = expected_dump.get(marker, 0)+count
    assert {i: dump.count(m.encode()) for i, m in enumerate(MARKERS) if m.encode() in dump} == expected_dump
    assert PENDING_COPIES == {}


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



def scan_media(root):
    files = [path for path in root.rglob("*") if path.is_file()]
    assert files, "[TEST] 검사할 저장 미디어가 없어요"
    for path in files:
        value = path.read_bytes()
        assert value.startswith(crypto.FILE_MAGIC), "[TEST] 미디어 평문이 남았어요"
        assert not value.startswith((b"\xff\xd8\xff", b"RIFF")) and value[4:8] != b"ftyp"
    return len(files)


def test_photo_video_audio_flow_leaves_no_plain_media_or_face_float_arrays(encrypted_env, monkeypatch):
    run_media_flow(encrypted_env, monkeypatch)
    assert scan_media(encrypted_env.root) > 0
    assert len(MEDIA_FIELDS) == 6
    if encrypted_env.mode == "db":
        with transaction() as connection:
            for item in FIELDS:
                if item.kind != "bytes" or item.table not in {"class_photo_faces", "face_gallery"}:
                    continue
                values = list(connection.scalars(text(
                    f'SELECT "{item.column}" FROM "{item.table}" WHERE "{item.column}" IS NOT NULL')))
                assert values
                for value in values:
                    sealed = bytes(value)
                    assert len(sealed) != 2048 and sealed.startswith(crypto.FILE_MAGIC)
                    assert len(crypto.decrypt_bytes(sealed, field=item.name)) == 2048


@pytest.mark.parametrize("raw", [b"\xff\xd8\xff[TEST]", b"RIFF[TEST]", b"\x00\x00\x00\x18ftyp[TEST]"])
def test_plaintext_scan_rejects_known_media_headers(tmp_path, raw):
    (tmp_path / "[TEST].bin").write_bytes(raw)
    with pytest.raises(AssertionError, match="평문"):
        scan_media(tmp_path)


ROOT = Path(__file__).resolve().parents[3]


def test_plaintext_markers_are_absent_from_logs_and_encrypted_backup(tmp_path):
    # 컬럼 목록을 복사하지 않고 SSOT의 모든 필드를 로그/백업 입력으로 포함한다.
    markers = {field.name: "평문검사-홍길동-010-0000-4321-" + field.name for field in FIELDS}
    data = json.dumps(markers, ensure_ascii=False).encode()
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logging.root.addHandler(handler)
    try:
        try:
            raise ValueError(data.decode())
        except ValueError:
            logging.getLogger("yuchion.api").exception("%s", markers, extra={"fields": markers})
    finally:
        logging.root.removeHandler(handler)
    assert all(marker not in output.getvalue() for marker in markers.values())
    script = f'source "{ROOT}/infra/backup/common.sh"; backup_key_check; backup_crypt encrypt'
    result = subprocess.run(["bash", "-c", script], input=gzip.compress(data), capture_output=True,
                            env=os.environ.copy(), check=True, timeout=45)
    archive = tmp_path / "db.sql.gz.gpg"
    archive.write_bytes(result.stdout)
    assert all(marker.encode() not in archive.read_bytes() for marker in markers.values())
    assert subprocess.run(["gunzip", "-c", str(archive)], capture_output=True).returncode != 0
    decrypt = script.replace("backup_crypt encrypt", "backup_crypt decrypt")
    restored = subprocess.run(["bash", "-c", decrypt], input=archive.read_bytes(), capture_output=True,
                              env=os.environ.copy(), check=True, timeout=45)
    assert gzip.decompress(restored.stdout) == data
    assert len(list(tmp_path.iterdir())) == 1


def test_postgresql_detail_and_sqlalchemy_parameters_do_not_reach_logs(seeded_db):
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import IntegrityError

    marker = "평문검사-홍길동-010-0000-4321"
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger = logging.getLogger("sqlalchemy.engine")
    previous = logger.level
    logger.setLevel(logging.INFO)
    logging.root.addHandler(handler)
    engine = create_engine(seeded_db.url, hide_parameters=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("CREATE TEMP TABLE pii_log_probe (value text UNIQUE)"))
            connection.execute(text("INSERT INTO pii_log_probe VALUES (:value)"), {"value": marker})
            try:
                connection.execute(text("INSERT INTO pii_log_probe VALUES (:value)"), {"value": marker})
            except IntegrityError as error:
                assert marker in str(error.orig)  # 실제 서버 DETAIL에 표지가 있는 실패를 재현한다.
                logger.exception("%s", error)
            else:
                raise AssertionError("중복 값 오류가 필요해요")
        assert marker not in output.getvalue() and "DETAIL" not in output.getvalue()
        assert "IntegrityError" in output.getvalue()
    finally:
        engine.dispose()
        logging.root.removeHandler(handler)
        logger.setLevel(previous)
