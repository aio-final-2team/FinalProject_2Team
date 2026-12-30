"""마이그레이션 head 카탈로그·설계 DDL 대조·up/down/up·시드·트랜잭션."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from argon2 import PasswordHasher
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import db
from app.core.schedule import KST
from app.mock import seed
from db.seeds.demo import seed_demo

ROOT = Path(__file__).resolve().parents[3]
CATALOG_0037 = {"tables": 61, "views": 2, "triggers": 2, "foreign_keys": 137, "columns": 582}
CATALOG_0038 = CATALOG_0037 | {"foreign_keys": 138, "columns": 583}
HEAD_REVISION = "0079"
# 0063: 안내문 문장별 대상 1표·10열·2FK, 0044: 정정 후보 1표·5열·2FK, 0039: 기록 4표·58열·8FK, 0046: 2열·1FK, 0050: 2열, 0064: 재발급 토큰 1표·10열·3FK, 0065: 휴대폰 기기 1표·6열·2FK와 알림 1열, 0068: 버스 시간표 1표·8열·2FK와 운행 3열·1FK, 0069: 보낸 사진의 받는 아이 1열, 0070: 원 일정 1표·9열·3FK, 0071: 알림 종류 하나(표·열 그대로), 0072: 자료 공통 제목 1열, 0073: 놓친 이야기 요약의 줄 수 제약(표·열 그대로), 0074: 식단 장부 1표·11열·2FK와 품목 이름 잇기 1표, 음식 이름 읽기 1표, 알레르기 물음의 답 1표, 0075: 자료끼리 엇갈린 곳에서 고른 쪽 1열·1FK, 0076: 원 일정의 상태·종류·행사 번호·원문 자리 4열.
HEAD_CATALOG = CATALOG_0038 | {"tables": 76, "triggers": 4, "foreign_keys": 172, "columns": 737}
BEFORE_0064 = {"tables": 66, "foreign_keys": 149}


def catalog(connection):
    # 확장 함수·Alembic 관리 표는 설계서의 표·컬럼 개수에서 뺀다.
    return connection.execute(text("""
        SELECT
          (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND c.relkind='r' AND c.relname<>'alembic_version') AS tables,
          (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND c.relkind='v') AS views,
          (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
           JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND NOT t.tgisinternal) AS triggers,
          (SELECT count(*) FROM pg_constraint k JOIN pg_namespace n ON n.oid=k.connamespace
           WHERE n.nspname='public' AND k.contype='f') AS foreign_keys,
          (SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
           JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND c.relkind='r' AND c.relname<>'alembic_version'
           AND a.attnum>0 AND NOT a.attisdropped) AS columns
    """)).mappings().one()


def schema_dump():
    container = os.getenv("TEST_DB_CONTAINER")
    if container:
        args = ["docker", "exec", container, "pg_dump", "-U", "yuchion", "-d", "yuchion_test"]
        env = os.environ.copy()
    else:
        executable = shutil.which("pg_dump")
        assert executable, "직접 DB 시험에는 pg_dump가 필요해요. tools/test_db.sh는 컨테이너 것을 써요."
        args = [executable]
        url = db.database_url()
        env = {**os.environ, "PGHOST": url.host or "localhost", "PGPORT": str(url.port or 5432),
               "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database or ""}
    result = subprocess.run([*args, "--schema-only", "--no-owner", "--no-privileges"],
                            env=env, text=True, capture_output=True, check=True)
    # 최근 pg_dump의 무작위 psql 보호 키만 제외한다. DDL 본문은 그대로 비교한다.
    dump = "\n".join(line for line in result.stdout.splitlines()
                     if not line.startswith(("\\restrict ", "\\unrestrict ")))
    return requests_column_order(dump)


def requests_column_order(dump):
    # 0040은 위험 칸을 DROP/ADD한다. 복구한 칸의 위치만 정규화하고 타입·제약은 모두 비교한다.
    head, marker, tail = dump.partition("CREATE TABLE public.requests (\n")
    if not marker:
        return dump
    body, end, rest = tail.partition("\n);\n")
    lines = body.splitlines()
    column = next((line for line in lines if line.startswith("    risk_confidence ")), None)
    if column:
        lines.remove(column)
        lines.insert(next(i for i, line in enumerate(lines) if line.startswith("    CONSTRAINT ")), column)
    return head + marker + "\n".join(lines) + end + rest


def request_snapshot(row):
    # 0040의 빈 위험 칸 교체와 0050의 빈 상담 방식, 0067의 빈 할 날만 제외한다. 값이 있으면 비교를 생략하지 않고 실패시킨다.
    row = dict(row)
    assert row.pop("risk_reason", None) is None
    assert row.pop("risk_confidence", None) is None
    assert row.pop("consult_mode", None) is None
    assert row.pop("care_date", None) is None  # 0067의 할 날. 시드 요청은 비어 있어요
    return row


def test_upgrade_downgrade_upgrade(db_engine, alembic_config):
    command.upgrade(alembic_config, "head")
    with db_engine.connect() as connection:
        first_catalog = dict(catalog(connection))
    assert first_catalog == HEAD_CATALOG
    first_dump = schema_dump()

    # 0047의 배정·검토·감사 스키마를 보존하며 얼굴 등록과 상담 방식·녹음 상태만 왕복해요.
    command.downgrade(alembic_config, "0047")
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0047"
        assert dict(catalog(connection)) == HEAD_CATALOG | BEFORE_0064 | {"triggers": 2, "columns": 648}
    prior_dump = schema_dump()
    command.upgrade(alembic_config, "head")
    assert schema_dump() == first_dump
    command.downgrade(alembic_config, "0047")
    assert schema_dump() == prior_dump
    command.upgrade(alembic_config, "head")
    assert schema_dump() == first_dump

    command.downgrade(alembic_config, "base")
    with db_engine.connect() as connection:
        assert dict(catalog(connection)) == dict.fromkeys(first_catalog, 0)
        assert connection.scalar(text("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                                      "WHERE n.nspname='public'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM pg_extension WHERE extname IN ('vector','btree_gist')")) == 0

    command.upgrade(alembic_config, "head")
    with db_engine.connect() as connection:
        assert dict(catalog(connection)) == first_catalog
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD_REVISION
    assert schema_dump() == first_dump

    # 최신 설계를 직접 적용한 스키마도 마이그레이션 head와 같아야 한다.
    command.downgrade(alembic_config, "base")
    with db_engine.begin() as connection:
        connection.exec_driver_sql((ROOT / "Docs/Step2/db_schema_draft.sql").read_text(encoding="utf-8"))
    assert schema_dump() == first_dump
    command.stamp(alembic_config, "head")


def test_0062_downgrade_returns_failed_photo_to_processing(seeded_db, alembic_config):
    photo_id = uuid4()
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO class_photos
            (id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
            VALUES (:id,:org,:class,:user,'2026-11-30','[TEST] 0062','image/jpeg',1,:sha,'failed')"""),
            {"id": photo_id, "org": seed.ORG, "class": seed.CLASS_STAR, "user": seed.TEACHER, "sha": "0" * 64})
        connection.execute(text("""INSERT INTO events(org_id,actor_type,action,detail)
            VALUES (:org,'system','class_photo_failed',CAST(:detail AS jsonb))"""),
            {"org": seed.ORG, "detail": json.dumps({"photo_ids": [str(photo_id)], "reason": "expired"})})
        connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','child_records_purged')"),
                           {"org": seed.ORG})
        connection.execute(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key)
            VALUES (:org,:user,'class_photo_failed','[TEST]','[TEST] 0062')"""),
            {"org": seed.ORG, "user": seed.TEACHER})

    command.downgrade(alembic_config, "0044")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM class_photos WHERE id=:id"), {"id": photo_id}) == "processing"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='class_photo_failed'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='child_records_purged'")) == 1
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind='class_photo_failed'")) == 0
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='child_records_purged'")) == 1


def test_withdrawal_0035_backfill_and_round_trip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0034")
    before = schema_dump()
    first = datetime(2024, 1, 1, tzinfo=UTC)
    with seeded_db.begin() as connection:
        for child, withdrawn, days in ((seed.CHILD, True, 1), (seed.CHILD, True, 0),
                                       (seed.CHILD, False, -1), (seed.demo_id("503"), False, 0)):
            connection.execute(text("""
                INSERT INTO events(org_id,actor_type,action,detail,created_at)
                VALUES (:org,'system','photo_scope_changed',CAST(:detail AS jsonb),:at)
            """), {"org": seed.ORG, "detail": json.dumps({"child_id": str(child), "withdrawn": withdrawn}),
                   "at": first + timedelta(days=days)})
    for attempt in range(2):
        command.upgrade(alembic_config, "0035")
        with seeded_db.begin() as connection:
            assert connection.execute(text("SELECT id,withdrawn_at FROM children WHERE withdrawn_at IS NOT NULL")).all() == [
                (seed.CHILD, first)]
            assert not connection.scalar(text("SELECT count(*) FROM events WHERE action='child_records_purged'"))
            if not attempt:
                connection.execute(text("""INSERT INTO events(org_id,actor_type,action)
                    VALUES (:org,'system','child_records_purged')"""), {"org": seed.ORG})
        if not attempt:
            command.downgrade(alembic_config, "0034")
            assert schema_dump() == before


def test_note_activity_0033_backfill_constraints_and_round_trip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0032")
    before_dump = schema_dump()
    with seeded_db.begin() as connection:
        before = dict(connection.execute(text("""
            INSERT INTO daily_note_inputs (org_id,classroom_id,author_id,note_date,activities,supplies)
            VALUES (:org,:class,:teacher,'2026-11-20','[TEST] 기존 활동','[TEST] 준비물') RETURNING *
        """), {"org": seed.ORG, "class": seed.CLASS_STAR, "teacher": seed.TEACHER}).mappings().one())
        old_event = connection.scalar(text("""
            INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','created') RETURNING id
        """), {"org": seed.ORG})

    command.upgrade(alembic_config, "head")
    items = [{"title": "[TEST] 놀이", "text": "[TEST] 활동 글", "sources": ["teacher"], "confirmed": True}]
    with seeded_db.begin() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert dict(connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == {**before, "activity_items": []}
        for value in ([], items):
            saved = connection.scalar(text("""
                UPDATE daily_note_inputs SET activity_items=CAST(:value AS jsonb)
                WHERE id=:id RETURNING activity_items
            """), {"id": before["id"], "value": json.dumps(value, ensure_ascii=False)})
            assert saved == value
        for invalid in (None, "null", "{}", '"[TEST] 글"', "1", "true"):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(text("UPDATE daily_note_inputs SET activity_items=CAST(:value AS jsonb) WHERE id=:id"),
                                   {"id": before["id"], "value": invalid})
            assert error.value.orig.sqlstate == ("23502" if invalid is None else "23514")
            if invalid is not None:
                assert error.value.orig.diag.constraint_name == "daily_note_inputs_activity_items_array"
        assert connection.scalar(text("""
            INSERT INTO daily_note_inputs (org_id,classroom_id,author_id,note_date)
            VALUES (:org,:class,:teacher,'2026-11-21') RETURNING activity_items
        """), {"org": seed.ORG, "class": seed.CLASS_STAR, "teacher": seed.TEACHER}) == []
        connection.execute(text("""
            INSERT INTO events(org_id,actor_type,action)
            VALUES (:org,'system','note_activities_suggested')
        """), {"org": seed.ORG})

    command.downgrade(alembic_config, "0032")
    seeded_db.dispose()
    assert schema_dump() == before_dump
    with seeded_db.begin() as connection:
        assert dict(connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == before
        assert connection.scalar(text("SELECT count(*) FROM events WHERE id=:id"), {"id": old_event}) == 1
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='note_activities_suggested'")) == 0
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) "
                                    "VALUES (:org,'system','note_activities_suggested')"), {"org": seed.ORG})
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert connection.scalar(text("SELECT activity_items FROM daily_note_inputs WHERE id=:id"),
                                 {"id": before["id"]}) == []


def test_child_memos_backfill_constraints_and_revision_round_trip(db_engine, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0001")
    with db_engine.begin() as connection:
        seed_demo(connection)
        before = dict(connection.execute(text("""
            INSERT INTO daily_note_inputs (org_id, classroom_id, author_id, note_date, activities, supplies)
            VALUES (:org, :classroom, :author, '2026-11-20', '[TEST] 블록 놀이', '[TEST] 수건')
            RETURNING *
        """), {"org": seed.ORG, "classroom": seed.CLASS_STAR, "author": seed.TEACHER}).mappings().one())
    v1_dump = schema_dump()

    command.upgrade(alembic_config, "head")
    with db_engine.begin() as connection:
        assert dict(connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == {**before, "child_memos": [], "activity_items": []}
        memos = [{"child_id": str(seed.CHILD), "memo": "  블록으로 높은 탑을 쌓음\n함께 놀이  "}]
        for value in ([], memos):
            saved = connection.scalar(text("""
                UPDATE daily_note_inputs SET child_memos=CAST(:value AS jsonb)
                WHERE id=:id RETURNING child_memos
            """), {"id": before["id"], "value": json.dumps(value, ensure_ascii=False)})
            assert saved == value
        # SQL NULL과 JSON null·객체·문자열·숫자·불리언을 각각 거부한다.
        for invalid in (None, "null", "{}", '"메모"', "1", "true"):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(text("UPDATE daily_note_inputs SET child_memos=CAST(:value AS jsonb) WHERE id=:id"),
                                   {"id": before["id"], "value": invalid})
            assert error.value.orig.sqlstate == ("23502" if invalid is None else "23514")
            if invalid is not None:
                assert error.value.orig.diag.constraint_name == "daily_note_inputs_child_memos_array"
        assert connection.scalar(text("SELECT child_memos FROM daily_note_inputs WHERE id=:id"),
                                 {"id": before["id"]}) == memos
        # 새 입력도 생략하면 빈 배열을 받는다.
        assert connection.scalar(text("""
            INSERT INTO daily_note_inputs (org_id, classroom_id, author_id, note_date)
            VALUES (:org, :classroom, :author, '2026-11-21') RETURNING child_memos
        """), {"org": seed.ORG, "classroom": seed.CLASS_STAR, "author": seed.TEACHER}) == []

    command.downgrade(alembic_config, "0001")
    assert schema_dump() == v1_dump
    with db_engine.connect() as connection:
        assert dict(catalog(connection)) == {"tables": 27, "views": 2, "triggers": 2, "foreign_keys": 57, "columns": 266}
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        assert dict(connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == before

    command.upgrade(alembic_config, "head")
    with db_engine.begin() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD_REVISION
        assert dict(connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == {**before, "child_memos": [], "activity_items": []}
        connection.execute(text("DELETE FROM daily_note_inputs"))


def test_requeue_action_upgrade_downgrade_preserves_requests_and_old_events(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        original = connection.scalar(text("""
            INSERT INTO events(org_id,request_id,actor_type,action)
            VALUES (:org,:request,'system','created') RETURNING id
        """), {"org": seed.ORG, "request": seed.REQUEST_COUGH})
        connection.execute(text("""
            INSERT INTO events(org_id,request_id,actor_type,action)
            VALUES (:org,:request,'system','agent_requeued')
        """), {"org": seed.ORG, "request": seed.REQUEST_COUGH})
        request_before = request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                                 {"id": seed.REQUEST_COUGH}).mappings().one())
    command.downgrade(alembic_config, "0005")
    # 없어진 칸을 포함하는 SELECT * 준비 구문이 풀 연결에 남지 않게 해요.
    seeded_db.dispose()
    request_before.pop("care_detail")  # 0012보다 이전 판에는 없는 칸이에요.
    assert request_before.pop("source_note_id") is None  # 0019보다 이전 판에는 없는 칸이에요.
    assert request_before.pop("intent") is None  # 0022보다 이전 판에는 없는 칸이에요.
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM events WHERE id=:id"), {"id": original}) == 1
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='agent_requeued'")) == 0
        assert request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                       {"id": seed.REQUEST_COUGH}).mappings().one()) == request_before
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','agent_requeued')"),
                               {"org": seed.ORG})
        assert error.value.orig.diag.constraint_name == "events_action_check"
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','agent_requeued')"),
                           {"org": seed.ORG})
        assert dict(catalog(connection)) == HEAD_CATALOG


def test_0012_care_backfill_and_downgrade_remove_only_new_events_and_notifications(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0011")
    inputs = [
        ("medication", {"medication_name": "[TEST] 시럽", "medication_dose": "2.5mL", "medication_time": "점심 뒤"}),
        ("pickup", {"pickup_guardian_id": str(seed.PARENT), "pickup_name": "[TEST] 보호자", "pickup_relation": "mother"}),
        ("medication", {"medication_name": "[TEST] 약", "medication_dose": None}),
        ("pickup", {}),
        ("inquiry", {"medication_name": "[TEST] 일반 문의의 별도 정보"}),
    ]
    requests, receipts = {}, {}
    with seeded_db.begin() as connection:
        for index, (kind, fields) in enumerate(inputs):
            request_id = connection.scalar(text("""
                INSERT INTO requests (org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
                VALUES (:org,:class,:child,:parent,:key,:kind,'[TEST] 0012 접수') RETURNING id
            """), {"org": seed.ORG, "class": seed.CLASS_STAR, "child": seed.CHILD, "parent": seed.PARENT,
                   "key": f"[TEST] care-backfill-{index}", "kind": kind})
            requests[request_id] = fields if kind in ("medication", "pickup") else {}
            detail = {**fields, "trace_id": f"[TEST] receipt-{index}"}
            row = dict(connection.execute(text("""
                INSERT INTO events (org_id,request_id,actor_type,actor_id,action,to_status,detail)
                VALUES (:org,:request,'user',:parent,'created','received',CAST(:detail AS jsonb)) RETURNING *
            """), {"org": seed.ORG, "request": request_id, "parent": seed.PARENT,
                   "detail": json.dumps(detail, ensure_ascii=False)}).mappings().one())
            receipts[row["id"]] = row
        # 추가 글·교직원 확인 이력의 값은 접수 입력이 아니므로 그대로 남아요.
        untouched = dict(connection.execute(text("""
            INSERT INTO events (org_id,request_id,actor_type,action,to_status,detail)
            VALUES (:org,:request,'system','checked','assigned',
                    '{"pickup_snapshot": {"pickup_name": "[TEST] 확인 당시 인계자"}}') RETURNING *
        """), {"org": seed.ORG, "request": list(requests)[1]}).mappings().one())
        no_receipt = connection.scalar(text("""
            INSERT INTO requests (org_id,requester_id,client_request_id,type,body)
            VALUES (:org,:parent,'[TEST] no-receipt','pickup','[TEST] 접수 이력 없는 기존 요청') RETURNING id
        """), {"org": seed.ORG, "parent": seed.PARENT})
        connection.execute(text("""
            INSERT INTO notifications (org_id,recipient_id,kind,title,dedupe_key)
            VALUES (:org,:parent,'care_confirmed','[TEST] 이전 알림','[TEST] 0011-notification')
        """), {"org": seed.ORG, "parent": seed.PARENT})
    old_dump = schema_dump()

    command.upgrade(alembic_config, "head")
    new_actions = ("message_added", "out_of_scope_answered", "cancelled", "care_updated",
                   "daily_note_corrected", "slot_conflict_reproposed", "report_acknowledged")
    new_kinds = ("parent_message", "reassigned", "consultation_booked", "note_corrected", "cancelled", "care_rejected")
    with seeded_db.begin() as connection:
        assert dict(connection.execute(text("SELECT id,care_detail FROM requests WHERE id=ANY(:ids)"),
                                       {"ids": list(requests)}).all()) == requests
        assert connection.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": no_receipt}) == {}
        for event_id, before in receipts.items():
            after = dict(connection.execute(text("SELECT * FROM events WHERE id=:id"), {"id": event_id}).mappings().one())
            fields = requests[before["request_id"]]
            expected = {"trace_id": before["detail"]["trace_id"], "fields": sorted(fields)}
            if before["request_id"] == list(requests)[-1]:
                expected = before["detail"]  # 일반 문의는 백필·이력 정리 대상이 아니에요.
            assert after == {**before, "detail": expected}
        assert dict(connection.execute(text("SELECT * FROM events WHERE id=:id"),
                                       {"id": untouched["id"]}).mappings().one()) == untouched
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(text("UPDATE requests SET care_detail=NULL WHERE id=:id"), {"id": no_receipt})
        assert error.value.orig.sqlstate == "23502"
        for action in new_actions:
            connection.execute(text("INSERT INTO events (org_id,actor_type,action) VALUES (:org,'system',:action)"),
                               {"org": seed.ORG, "action": action})
        for kind in new_kinds:
            connection.execute(text("""
                INSERT INTO notifications (org_id,recipient_id,kind,title,dedupe_key)
                VALUES (:org,:parent,:kind,'[TEST] 새 알림',:key)
            """), {"org": seed.ORG, "parent": seed.PARENT, "kind": kind, "key": f"[TEST] 0012-{kind}"})
        for table, column in (("events", "action"), ("notifications", "kind")):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(text(f"UPDATE {table} SET {column}='[TEST] invalid'"))
            assert error.value.orig.diag.constraint_name == f"{table}_{column}_check"
        events_before = connection.execute(text("SELECT * FROM events ORDER BY id")).mappings().all()
        notifications_before = connection.execute(text("SELECT * FROM notifications ORDER BY id")).mappings().all()
    old_events = [e for e in events_before if e["action"] not in new_actions]
    # 0065의 pushed_at은 0011로 내리면 없어지는 칸이라 비교에서 뺀다.
    old_notifications = [{k: v for k, v in n.items() if k != "pushed_at"} for n in notifications_before
                         if n["kind"] not in new_kinds]

    command.downgrade(alembic_config, "0011")
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0011"
        assert connection.scalar(text("""
            SELECT count(*) FROM information_schema.columns WHERE table_name='requests' AND column_name='care_detail'
        """)) == 0
        for before in old_events:
            expected = receipts.get(before["id"], before)
            assert dict(connection.execute(text("SELECT * FROM events WHERE id=:id"),
                                           {"id": before["id"]}).mappings().one()) == expected
        assert connection.scalar(text("SELECT count(*) FROM events")) == len(old_events)
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action=ANY(:values)"),
                                 {"values": list(new_actions)}) == 0
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind=ANY(:values)"),
                                 {"values": list(new_kinds)}) == 0
        assert [{k: v for k, v in n.items() if k != "pushed_at"} for n in
                connection.execute(text("SELECT * FROM notifications ORDER BY id")).mappings()] == old_notifications
        for table, column, value in (("events", "action", new_actions[0]), ("notifications", "kind", new_kinds[0])):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(text(f"UPDATE {table} SET {column}=:value"), {"value": value})
            assert error.value.orig.diag.constraint_name == f"{table}_{column}_check"
    assert schema_dump() == old_dump

    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert connection.execute(text("SELECT * FROM events ORDER BY id")).mappings().all() == old_events
        assert [{k: v for k, v in n.items() if k != "pushed_at"} for n in
                connection.execute(text("SELECT * FROM notifications ORDER BY id")).mappings()] == old_notifications
        assert connection.scalar(text("SELECT bool_and(convalidated) FROM pg_constraint "
                                      "WHERE conname IN ('events_action_check','notifications_kind_check')")) is True
        # 새 값이 없는 DB의 downgrade는 제약 검증 상태까지 원래 스키마와 같아요.
        connection.execute(text("DELETE FROM events WHERE action=ANY(:values)"), {"values": list(new_actions)})
        connection.execute(text("DELETE FROM notifications WHERE kind=ANY(:values)"), {"values": list(new_kinds)})
    command.downgrade(alembic_config, "0011")
    assert schema_dump() == old_dump
    command.upgrade(alembic_config, "head")


def test_consultation_report_acknowledge_downgrade_removes_only_new_decisions(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0013")
    old_dump = schema_dump()
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        rid = connection.scalar(text("""
            INSERT INTO requests (org_id,requester_id,client_request_id,type,body)
            VALUES (:org,:parent,'[TEST] acknowledge-migration','consultation','[TEST] 원장 보고') RETURNING id
        """), {"org": seed.ORG, "parent": seed.PARENT})
        cid = connection.scalar(text("""
            INSERT INTO cards (org_id,request_id,kind,assignee_id)
            VALUES (:org,:request,'director_report',:director) RETURNING id
        """), {"org": seed.ORG, "request": rid, "director": seed.DIRECTOR})
        row = dict(connection.execute(text("""
            INSERT INTO approvals (org_id,card_id,card_version,decided_by,decision)
            VALUES (:org,:card,1,:director,'acknowledge') RETURNING *
        """), {"org": seed.ORG, "card": cid, "director": seed.DIRECTOR}).mappings().one())
        old = dict(connection.execute(text("""
            INSERT INTO approvals (org_id,card_id,card_version,decided_by,decision,reason_text)
            VALUES (:org,:card,2,:director,'hold','[TEST] 이전 보류 결정') RETURNING *
        """), {"org": seed.ORG, "card": cid, "director": seed.DIRECTOR}).mappings().one())
    command.downgrade(alembic_config, "0013")
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM approvals WHERE decision='acknowledge'")) == 0
        assert dict(connection.execute(text("SELECT * FROM approvals WHERE id=:id"),
                                       {"id": old["id"]}).mappings().one()) == old
        assert connection.scalar(text("SELECT convalidated FROM pg_constraint WHERE conname='approvals_decision_check'")) is True
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(text("UPDATE approvals SET decision='acknowledge' WHERE id=:id"), {"id": old["id"]})
        assert error.value.orig.diag.constraint_name == "approvals_decision_check"
    assert schema_dump() == old_dump
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM approvals WHERE id=:id"), {"id": row["id"]}) == 0
        assert dict(connection.execute(text("SELECT * FROM approvals WHERE id=:id"),
                                       {"id": old["id"]}).mappings().one()) == old
        assert connection.scalar(text("SELECT convalidated FROM pg_constraint WHERE conname='approvals_decision_check'")) is True
        connection.execute(text("DELETE FROM approvals WHERE id=:id"), {"id": row["id"]})
    command.downgrade(alembic_config, "0013")
    assert schema_dump() == old_dump
    command.upgrade(alembic_config, "head")


def test_note_original_backfill_and_event_fk_revision_round_trip(db_engine, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0002")
    with db_engine.begin() as connection:
        seed_demo(connection)
        input_id = connection.scalar(text("""
            INSERT INTO daily_note_inputs (org_id,classroom_id,author_id,note_date)
            VALUES (:org,:class,:author,'2026-11-20') RETURNING id
        """), {"org": seed.ORG, "class": seed.CLASS_STAR, "author": seed.TEACHER})
        note_id = connection.scalar(text("""
            INSERT INTO daily_notes (org_id,input_id,child_id,note_date,content)
            VALUES (:org,:input,:child,'2026-11-20','{"items": []}') RETURNING id
        """), {"org": seed.ORG, "input": input_id, "child": seed.CHILD})
    old_dump = schema_dump()
    command.upgrade(alembic_config, "head")
    with db_engine.begin() as connection:
        assert connection.scalar(text("SELECT ai_original FROM daily_notes WHERE id=:id"), {"id": note_id}) == {"items": []}
        other_org = connection.scalar(text("INSERT INTO organizations (name) VALUES ('[TEST] 다른 기관') RETURNING id"))
        for action in ("daily_note_drafted", "daily_note_edited", "daily_note_confirmed", "daily_note_sent"):
            connection.execute(text("""
                INSERT INTO events (org_id,daily_note_id,actor_type,action)
                VALUES (:org,:note,'system',:action)
            """), {"org": seed.ORG, "note": note_id, "action": action})
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(text("""
                INSERT INTO events (org_id,daily_note_id,actor_type,action)
                VALUES (:org,:note,'system','daily_note_drafted')
            """), {"org": other_org, "note": note_id})
        assert error.value.orig.sqlstate == "23503"
    command.downgrade(alembic_config, "0002")
    assert schema_dump() == old_dump
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 1
        assert connection.scalar(text("SELECT count(*) FROM events")) == 0
    command.upgrade(alembic_config, "head")
    with db_engine.connect() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert connection.scalar(text("SELECT ai_original FROM daily_notes WHERE id=:id"), {"id": note_id}) == {"items": []}


def test_0015_note_correction_backfill_constraints_and_round_trip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0014")
    with seeded_db.begin() as connection:
        input_id = connection.scalar(text("""
            INSERT INTO daily_note_inputs (org_id,classroom_id,author_id,note_date)
            VALUES (:org,:class,:author,'2026-11-20') RETURNING id
        """), {"org": seed.ORG, "class": seed.CLASS_STAR, "author": seed.TEACHER})
        before = dict(connection.execute(text("""
            INSERT INTO daily_notes (org_id,input_id,child_id,note_date,status,content,ai_original,
                                     confirmed_by,confirmed_at,sent_at)
            VALUES (:org,:input,:child,'2026-11-20','sent','{"items": []}','{"items": []}',:teacher,now(),now())
            RETURNING *
        """), {"org": seed.ORG, "input": input_id, "child": seed.CHILD, "teacher": seed.TEACHER}).mappings().one())
    old_dump = schema_dump()
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert dict(connection.execute(text("SELECT * FROM daily_notes WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == {
            **before, "version": 1, "corrected_at": None, "supplies_checked_at": None}
        for value, state in ((0, "23514"), (None, "23502")):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                connection.execute(text("UPDATE daily_notes SET version=:version WHERE id=:id"),
                                   {"id": before["id"], "version": value})
            assert error.value.orig.sqlstate == state
        connection.execute(text("UPDATE daily_notes SET version=2,corrected_at=now() WHERE id=:id"), {"id": before["id"]})
        event_id = connection.scalar(text("""
            INSERT INTO events (org_id,daily_note_id,actor_type,actor_id,action,from_status,to_status,detail)
            VALUES (:org,:note,'user',:teacher,'daily_note_corrected','sent','sent',
                    CAST(:detail AS jsonb)) RETURNING id
        """), {"org": seed.ORG, "note": before["id"], "teacher": seed.TEACHER,
               "detail": json.dumps({"reason_text": "[TEST] 정정", "version": 2})})
        event = dict(connection.execute(text("SELECT * FROM events WHERE id=:id"), {"id": event_id}).mappings().one())
    command.downgrade(alembic_config, "0014")
    assert schema_dump() == old_dump
    with seeded_db.connect() as connection:
        assert dict(connection.execute(text("SELECT * FROM daily_notes WHERE id=:id"),
                                       {"id": before["id"]}).mappings().one()) == before
        assert dict(connection.execute(text("SELECT * FROM events WHERE id=:id"), {"id": event_id}).mappings().one()) == event
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert dict(connection.execute(text("SELECT * FROM events WHERE id=:id"), {"id": event_id}).mappings().one()) == event
        # 보존 확인을 마친 이 시험의 0012 이력은 정리해 다음 base 왕복 시험과 격리해요.
        connection.execute(text("DELETE FROM events WHERE id=:id"), {"id": event_id})


def test_seed_twice_keeps_same_rows_and_password_hash(db_engine, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    # CLI부터 시험해서 import 경로·DATABASE_URL·트랜잭션도 함께 확인한다.
    root = Path(__file__).resolve().parents[3]
    env = {**os.environ, "PYTHONPATH": str(root / "apps/api")}

    def run_seed(*args):
        subprocess.run([sys.executable, "-m", "db.seeds.demo", *args], cwd=root, env=env,
                       capture_output=True, text=True, check=True)
    tables = ("organizations", "classrooms", "users", "classroom_staff", "children", "child_guardians", "rooms",
              "documents", "document_chunks", "requests", "feed_posts", "feed_photos", "feed_photo_children")

    def snapshot():
        with db_engine.connect() as connection:
            return {table: connection.execute(text(f"SELECT * FROM {table} ORDER BY 1, 2")).mappings().all()
                    for table in tables}

    run_seed()
    first = snapshot()
    run_seed()
    assert snapshot() == first
    assert {table: len(rows) for table, rows in first.items()} == dict(zip(tables, (2, 3, 39, 2, 41, 36, 1, 3, 3, 25, 7, 5, 5), strict=True))
    classrooms = {row["id"]: row for row in first["classrooms"]}
    assert (classrooms[seed.CLASS_STAR]["name"], classrooms[seed.CLASS_STAR]["age_group"]) == ("만 4세 별빛반", 4)
    assert (classrooms[seed.CLASS_SUN]["name"], classrooms[seed.CLASS_SUN]["age_group"]) == ("만 5세 햇님반", 5)
    assert first["organizations"][0]["id"] == seed.ORG
    assert first["organizations"][0]["is_virtual"] is True
    users = {row["id"]: row for row in first["users"]}
    for expected in seed.USERS:
        user = users[expected["id"]]
        for key in ("id", "role", "login_id", "display_name"):
            assert user[key] == expected[key]
        assert user["org_id"] == seed.ORG
        assert user["password_hash"].startswith("$argon2id$")
        assert PasswordHasher().verify(user["password_hash"], seed.DEMO_PASSWORD)
    children = {row["id"]: row for row in first["children"] if row["org_id"] == seed.ORG}
    assert children.keys() == {row["id"] for row in seed.CHILDREN}
    for expected in seed.CHILDREN:
        child = children[expected["id"]]
        assert (child["display_name"], child["classroom_id"], child["org_id"], child["is_virtual"]) == (
            expected["display_name"], expected["classroom_id"], seed.ORG, True)
    assert sum(row["classroom_id"] == seed.CLASS_STAR for row in children.values()) == 20
    assert sum(row["classroom_id"] == seed.CLASS_SUN for row in children.values()) == 20
    assert {seed.demo_id(f"55{n:02d}") for n in range(1, 20)} <= children.keys()
    assert {(row["classroom_id"], row["user_id"], row["valid_from"], row["valid_to"])
            for row in first["classroom_staff"]} == {
        (row["classroom_id"], row["user_id"], row["valid_from"], row["valid_to"])
        for row in seed.CLASSROOM_STAFF}
    assert {(row["child_id"], row["user_id"], row["relation"]) for row in first["child_guardians"]} == {
        (child["id"], guardian, seed.GUARDIAN_RELATIONS.get((child["id"], guardian), "other"))
        for child in seed.CHILDREN for guardian in child["guardian_ids"]} | {
            (seed.NEIGHBORHOOD_CHILD, seed.NEIGHBORHOOD_PARENT, "other")}
    requests = {row["id"]: row for row in first["requests"]}
    for expected in seed.DEMO_NOTE_REQUESTS:
        assert all(requests[expected["id"]][key] == value for key, value in expected.items())
        assert requests[expected["id"]]["org_id"] == seed.ORG
    documents = {row["id"]: row for row in first["documents"]}
    chunks = {row["document_id"]: row["content"] for row in first["document_chunks"]}
    for document_id, title, kind, status, content in seed.DEMO_DOCUMENTS:
        assert (documents[document_id]["title"], documents[document_id]["doc_type"],
                documents[document_id]["status"], chunks[document_id]) == (title, kind, status, content)

    # 날짜 갱신은 데모 요청과 첫 보호자 메시지를 맞춘다. 일반 요청은 그대로 둔다.
    unrelated = uuid4()
    with db_engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO requests (id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body,created_at)
            SELECT :id,org_id,classroom_id,child_id,requester_id,:key,type,'[TEST] 일반 요청',created_at
            FROM requests WHERE id=:source
        """), {"id": unrelated, "key": f"test:{unrelated}", "source": seed.REQUEST_COUGH})
    before_refresh = snapshot()
    start = datetime.now(UTC)
    run_seed("--refresh-note-requests")
    end = datetime.now(UTC)
    refreshed = snapshot()
    originals = {r["id"]: r["created_at"] for r in seed.DEMO_NOTE_REQUESTS if "created_at" in r}
    latest = max(value.astimezone(KST).date() for value in originals.values())
    shift = end.astimezone(KST).date() - latest
    for table in tables:
        if table != "requests":
            assert refreshed[table] == before_refresh[table]
            continue
        for old, new in zip(before_refresh[table], refreshed[table], strict=True):
            if old["id"] == unrelated or old["type"] == "consultation":
                assert new == old
            else:
                if old["id"] in originals:
                    assert new["created_at"] == originals[old["id"]] + shift
                else:
                    assert start <= new["created_at"] <= end
                assert dict(new) == {**old, "created_at": new["created_at"]}
    assert max(r["created_at"].astimezone(KST).date() for r in refreshed["requests"]
               if r["id"] in originals) == end.astimezone(KST).date()
    run_seed()
    assert snapshot() == refreshed


@pytest.mark.parametrize("now", ["2026-12-31T15:05:00+00:00", "2026-11-09T14:55:00+00:00"])
def test_refresh_requests_preserves_fixture_offsets_and_daily_input(seeded_db, monkeypatch, now):
    from db.seeds import demo
    from app.core.constants import NOTE_REQUEST_TYPES
    from app.modules.daily_notes.runner import _payload

    current = datetime.fromisoformat(now)

    class Clock:
        @staticmethod
        def now(tz):
            return current.astimezone(tz)

    monkeypatch.setattr(demo, "datetime", Clock)
    today = current.astimezone(KST).date()
    originals = {r["id"]: r["created_at"] for r in seed.DEMO_NOTE_REQUESTS if "created_at" in r}
    shift = today - max(dt.astimezone(KST).date() for dt in originals.values())
    with seeded_db.begin() as connection:
        first_messages = dict(connection.execute(text("SELECT request_id,id FROM request_messages")).all())
        extra = connection.scalar(text("""
            INSERT INTO request_messages (org_id,request_id,sender_type,sender_id,body,created_at)
            SELECT org_id,id,'user',requester_id,'[TEST] 추가 대화',created_at + interval '1 minute'
            FROM requests WHERE id=:id RETURNING id
        """), {"id": seed.demo_id("7214")})
        extra_before = dict(connection.execute(text("SELECT * FROM request_messages WHERE id=:id"),
                                               {"id": extra}).mappings().one())
        for _ in range(2):
            seed_demo(connection, refresh_note_requests=True)
            actual = dict(connection.execute(text("SELECT id,created_at FROM requests")).all())
            messages = dict(connection.execute(text("SELECT id,created_at FROM request_messages")).all())
            assert all(messages[mid] == actual[rid] for rid, mid in first_messages.items())
            assert dict(connection.execute(text("SELECT * FROM request_messages WHERE id=:id"),
                                           {"id": extra}).mappings().one()) == extra_before
            assert len(messages) == len(first_messages) + 1
            for rid, original in originals.items():
                assert actual[rid] == original + shift
            assert actual[seed.REQUEST_COUGH] == actual[seed.REQUEST_PICKUP] == current
        for day in (today, today - timedelta(days=1)):
            # 오늘 초안에는 최신 fixture의 GR-02·10·19만, 전날 요청은 전날에 남아요.
            payload = _payload(connection, {"id": uuid4(), "org_id": seed.ORG,
                               "author_id": seed.TEACHER,
                               "classroom_id": seed.CLASS_STAR, "note_date": day,
                               "activities": "[TEST] 날짜 이동", "supplies": "", "child_memos": []})
            observed = {r["request_id"] for child in payload["children"] for r in child["requests"]}
            # 알림장 재료는 투약·귀가 요청만이에요(#406). 문의는 받은함에서만 다뤄요.
            care = set(connection.scalars(text("SELECT id FROM requests WHERE type = ANY(:types)"),
                                          {"types": list(NOTE_REQUEST_TYPES)}))
            assert observed == {str(rid) for rid, dt in actual.items()
                                if dt.astimezone(KST).date() == day and rid in care}
            if day == today:
                # 기침 문의(REQUEST_COUGH)와 GR-19 문의는 받은함 몫이라 빠져요.
                assert observed == {str(seed.REQUEST_PICKUP), *(str(seed.demo_id(f"72{n:02d}")) for n in (2, 10))}
    assert {r["id"]: r["created_at"] for r in seed.DEMO_NOTE_REQUESTS if "created_at" in r} == originals


def test_transaction_commits_and_rolls_back(db_engine, alembic_config):
    command.upgrade(alembic_config, "head")
    assert db.get_engine() is db_engine
    with db.transaction() as connection:
        org_id = connection.scalar(text("INSERT INTO organizations (name) VALUES ('[TEST] rollback') RETURNING id"))
    with pytest.raises(RuntimeError, match="rollback"):
        with db.transaction() as connection:
            connection.execute(text("UPDATE organizations SET name='changed' WHERE id=:id"), {"id": org_id})
            raise RuntimeError("rollback")
    with db.transaction() as connection:
        assert connection.scalar(text("SELECT name FROM organizations WHERE id=:id"), {"id": org_id}) == "[TEST] rollback"
        connection.execute(text("DELETE FROM organizations WHERE id=:id"), {"id": org_id})


def test_0022_intent_round_trip_keeps_requests_and_checks_values(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET intent='notice' WHERE id=:id"), {"id": seed.REQUEST_COUGH})
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(text("UPDATE requests SET intent='[TEST] 모름' WHERE id=:id"), {"id": seed.REQUEST_COUGH})
        assert error.value.orig.diag.constraint_name == "requests_intent_check"
        before = request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                         {"id": seed.REQUEST_COUGH}).mappings().one())
    command.downgrade(alembic_config, "0021")
    seeded_db.dispose()  # 없어진 칸을 포함하는 SELECT * 준비 구문이 풀 연결에 남지 않게 해요.
    assert before.pop("intent") == "notice"
    with seeded_db.begin() as connection:
        assert request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                       {"id": seed.REQUEST_COUGH}).mappings().one()) == before
    command.upgrade(alembic_config, "head")
    seeded_db.dispose()
    with seeded_db.begin() as connection:
        # 다시 올려도 지운 분류는 복원하지 않아요(NULL = 분류 없음).
        assert connection.scalar(text("SELECT intent FROM requests WHERE id=:id"), {"id": seed.REQUEST_COUGH}) is None
        assert dict(catalog(connection)) == HEAD_CATALOG


def test_0023_video_constraints_and_downgrade_preserve_booking(seeded_db, alembic_config):
    from types import SimpleNamespace
    from app.core.consultation_video import new_room
    from tests.integration.api.test_consultation_reminders import booking

    bid, rid = booking(SimpleNamespace(engine=seeded_db))
    with seeded_db.begin() as connection:
        for mode, room in (("telephone", None), ("video", None), ("video", "short"), ("in_person", new_room())):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text("UPDATE consultation_bookings SET mode=:mode,video_room=:room WHERE id=:id"),
                                   {"id": bid, "mode": mode, "room": room})
        connection.execute(text("UPDATE consultation_bookings SET mode='video',video_room=:room WHERE id=:id"),
                           {"id": bid, "room": new_room()})
        before = dict(connection.execute(text("SELECT * FROM consultation_bookings WHERE id=:id"),
                                         {"id": bid}).mappings().one())
        for action in ("consultation_mode_changed", "consultation_joined", "created"):
            connection.execute(text("INSERT INTO events(org_id,request_id,actor_type,action) VALUES (:org,:rid,'system',:action)"),
                               {"org": seed.ORG, "rid": rid, "action": action})
    command.downgrade(alembic_config, "0022")
    seeded_db.dispose()
    for key in ("mode", "video_room", "recording_started_at"):
        before.pop(key)
    with seeded_db.connect() as connection:
        assert dict(connection.execute(text("SELECT * FROM consultation_bookings WHERE id=:id"),
                                       {"id": bid}).mappings().one()) == before
        assert connection.scalars(text("SELECT action FROM events WHERE request_id=:rid"), {"rid": rid}).all() == ["created"]
    command.upgrade(alembic_config, "head")
    seeded_db.dispose()
    with seeded_db.connect() as connection:
        assert connection.execute(text("SELECT mode,video_room FROM consultation_bookings WHERE id=:id"),
                                  {"id": bid}).one() == ("in_person", None)
        assert dict(catalog(connection)) == HEAD_CATALOG


def test_0050_video_shares_room_and_downgrade_stops_without_deleting(seeded_db, alembic_config):
    from types import SimpleNamespace
    from app.core.consultation_video import new_room
    from tests.integration.api.test_consultation_reminders import NOW, booking

    first, rid = booking(SimpleNamespace(engine=seeded_db))
    with seeded_db.begin() as c:
        c.execute(text("UPDATE consultation_bookings SET mode='video',video_room=:room WHERE id=:id"),
                  {"id": first, "room": new_room()})
        c.execute(text("UPDATE requests SET consult_mode='video' WHERE id=:id"), {"id": rid})
        for change in ("consult_mode='phone'", "type='inquiry'"):
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text(f"UPDATE requests SET {change} WHERE id=:id"), {"id": rid})
        c.execute(text("INSERT INTO events(org_id,request_id,actor_type,action) "
                       "VALUES (:org,:rid,'system','consultation_recording_changed')"), {"org": seed.ORG, "rid": rid})
    start = NOW - timedelta(minutes=20)
    second, _ = booking(SimpleNamespace(engine=seeded_db), start, teacher=seed.TEACHER_OTHER)
    with pytest.raises(Exception, match="시간이 겹친 화상 예약이 있어요"):
        command.downgrade(alembic_config, "0049")
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == HEAD_REVISION
        assert c.scalar(text("SELECT count(*) FROM consultation_bookings WHERE id IN (:a,:b)"), {"a": first, "b": second}) == 2
        c.execute(text("UPDATE consultation_bookings SET status='cancelled' WHERE id=:id"), {"id": second})
    command.downgrade(alembic_config, "0049")
    seeded_db.dispose()
    with seeded_db.connect() as c:
        assert c.scalars(text("SELECT action FROM events WHERE request_id=:id"), {"id": rid}).all() == ["checked"]
        assert dict(catalog(c)) == HEAD_CATALOG | BEFORE_0064 | {"columns": 648}
    command.upgrade(alembic_config, "head")
    seeded_db.dispose()


def test_0024_consultation_notes_constraints_and_round_trip(seeded_db, alembic_config, monkeypatch):
    from types import SimpleNamespace
    from app import backend
    from agents.consultations import FIXTURES
    from app.core import consultation_notes as service, media
    from app.modules.consultations import notes
    from tests.integration.api.test_consultation_reminders import booking, user
    from app.modules.consents import consents
    monkeypatch.setattr(backend, "consents", consents)
    monkeypatch.setattr(backend, "consultation_notes", notes)
    bid, _ = booking(SimpleNamespace(engine=seeded_db))
    note = service.upload(user(), bid, (FIXTURES / "consult-01.mp3").read_bytes())
    with seeded_db.begin() as c:
        before = dict(c.execute(text("SELECT * FROM consultation_bookings WHERE id=:id"), {"id": bid}).mappings().one())
        before.pop("recording_started_at")  # 0050에서 더한 칸
        for changes in ("status='confirmed'", "status='other'", "audio_path=NULL"):
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text(f"UPDATE consultation_notes SET {changes} WHERE booking_id=:id"), {"id": bid})
        foreign = c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        with pytest.raises(IntegrityError), c.begin_nested():
            c.execute(text("UPDATE consultation_notes SET org_id=:org WHERE booking_id=:id"), {"org": foreign, "id": bid})
        audio = c.scalar(text("SELECT audio_path FROM consultation_notes WHERE id=:id"), {"id": note["id"]})
    try:
        command.downgrade(alembic_config, "0023")
        seeded_db.dispose()
        with seeded_db.connect() as c:
            assert c.scalar(text("SELECT to_regclass('consultation_notes')")) is None
            assert dict(c.execute(text("SELECT * FROM consultation_bookings WHERE id=:id"), {"id": bid}).mappings().one()) == before
        command.upgrade(alembic_config, "head")
        seeded_db.dispose()
        with seeded_db.connect() as c:
            assert c.scalar(text("SELECT count(*) FROM consultation_notes")) == 0
            assert dict(catalog(c)) == HEAD_CATALOG
    finally:
        media.remove(audio)


def test_0025_neighborhood_migration_defaults_constraints_events_and_roundtrip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0024")
    seeded_db.dispose()
    previous = schema_dump()
    with seeded_db.begin() as connection:
        original = dict(connection.execute(text("SELECT * FROM feed_posts WHERE id=:id"),
                                           {"id": seed.demo_id("e05")}).mappings().one())
        event = connection.scalar(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','created') RETURNING id"),
                                  {"org": seed.ORG})
        for action in ("consultation_mode_changed", "consultation_joined"):
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action)"),
                               {"org": seed.ORG, "action": action})
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert not connection.scalar(text("SELECT bool_or(share_neighborhood) FROM feed_posts"))
        for value, post_id in ((None, seed.demo_id("e05")), (True, seed.demo_id("e01"))):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text("UPDATE feed_posts SET share_neighborhood=:value WHERE id=:id"),
                                   {"id": post_id, "value": value})
        connection.execute(text("UPDATE feed_posts SET share_neighborhood=true WHERE id=:id"), {"id": seed.demo_id("e05")})
        for action in ("neighborhood_shared", "neighborhood_unshared"):
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action)"),
                               {"org": seed.ORG, "action": action})
    command.downgrade(alembic_config, "0024")
    seeded_db.dispose()
    assert schema_dump() == previous
    with seeded_db.begin() as connection:
        assert dict(connection.execute(text("SELECT * FROM feed_posts WHERE id=:id"),
                                       {"id": seed.demo_id("e05")}).mappings().one()) == original
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action LIKE 'neighborhood_%'")) == 0
        assert connection.scalar(text("SELECT action FROM events WHERE id=:id"), {"id": event}) == "created"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action IN ('consultation_mode_changed','consultation_joined')")) == 2
    command.upgrade(alembic_config, "head")


def test_0026_growth_video_migration_constraints_and_roundtrip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0025")
    seeded_db.dispose()
    previous = schema_dump()
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        video_id = connection.scalar(text("""
            INSERT INTO growth_videos(org_id,child_id,requester_id,photo_ids)
            VALUES (:org,:child,:user,:photos) RETURNING id
        """), {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT,
               "photos": [seed.demo_id(f"f0{n}") for n in range(1, 4)]})
        assert connection.scalar(text("SELECT status FROM growth_videos WHERE id=:id"), {"id": video_id}) == "queued"
        invalid = [("status", "unknown"), ("photo_ids", []), ("photo_ids", [seed.demo_id("f01")] * 13),
                   ("size_bytes", -1), ("requester_id", seed.NEIGHBORHOOD_PARENT), ("child_id", seed.NEIGHBORHOOD_CHILD)]
        for field, value in invalid:
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text(f"UPDATE growth_videos SET {field}=:value WHERE id=:id"),
                                   {"value": value, "id": video_id})
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("""
                INSERT INTO growth_videos(org_id,child_id,requester_id,photo_ids)
                SELECT org_id,child_id,requester_id,photo_ids FROM growth_videos WHERE id=:id
            """), {"id": video_id})
        for status in ("running", "done", "failed", "expired"):
            connection.execute(text("UPDATE growth_videos SET status=:status WHERE id=:id"),
                               {"status": status, "id": video_id})
    command.downgrade(alembic_config, "0025")
    seeded_db.dispose()
    assert schema_dump() == previous
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as connection:
        assert dict(catalog(connection)) == HEAD_CATALOG
        assert connection.scalar(text("SELECT count(*) FROM growth_videos")) == 0


def test_0027_feed_engagement_migration_constraints_cascades_and_roundtrip(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0026")
    seeded_db.dispose()
    previous = schema_dump()
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        args = {"org": seed.NEIGHBORHOOD_ORG, "post": seed.demo_id("e05"), "user": seed.NEIGHBORHOOD_PARENT}
        like = text("INSERT INTO feed_likes(org_id,post_id,user_id) VALUES (:org,:post,:user)")
        comment = text("INSERT INTO feed_comments(org_id,post_id,author_id,body) VALUES (:org,:post,:user,:body) RETURNING id")
        connection.execute(like, args)
        cid = connection.scalar(comment, {**args, "body": "[TEST] 다른 원 댓글"})
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(like, args)
        for changes in ({"org": seed.ORG}, {"post": uuid4()}):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(like, {**args, **changes})
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(comment, {**args, "body": "[TEST] 기관 FK", **changes})
        for body in (None, "", " ", "가" * 1001):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(comment, {**args, "body": body})
        for action in ("consultation_mode_changed", "consultation_joined", "neighborhood_shared", "neighborhood_unshared",
                       "feed_liked", "feed_unliked", "feed_comment_created", "feed_comment_deleted"):
            connection.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:a)"), {**args, "a": action})
        connection.execute(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,subject_type,subject_id)
            VALUES (:org,:user,'feed_comment','[TEST] 댓글','feed_comment:test','feed_post',:post)"""), args)
        # 다른 원 사람의 반응도 글을 실제로 정리할 때 FK로 함께 지워요.
        connection.execute(text("DELETE FROM feed_posts WHERE id=:post"), args)
        assert connection.scalar(text("SELECT count(*) FROM feed_likes")) == 0
        assert connection.scalar(text("SELECT count(*) FROM feed_comments WHERE id=:id"), {"id": cid}) == 0
    command.downgrade(alembic_config, "0026")
    seeded_db.dispose()
    assert schema_dump() == previous
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action LIKE 'feed_comment_%' OR action IN ('feed_liked','feed_unliked')")) == 0
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind='feed_comment'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action IN ('consultation_mode_changed','consultation_joined','neighborhood_shared','neighborhood_unshared')")) == 4
    command.upgrade(alembic_config, "head")


def meetup_day(offset=0):
    """test_feed.py의 meetup_day와 같아요. 날짜를 박아 두면 그날이 지난 뒤 모임 후보가 없어 시험이 깨져요."""
    today = datetime.now(KST).date()
    return (today + timedelta(days=(1 - today.weekday()) % 7 + 7 + offset)).isoformat()


def test_0029_meetup_migration_downgrade_preserves_existing_rows_and_reseeds_times(seeded_db, alembic_config):
    from app.api.schemas.meetups import MeetupIn
    from app.core import users
    from app.modules.meetups import meetups

    user = users.get_user(seed.PARENT)
    row = meetups.create(user, seed.CLASS_STAR, MeetupIn(title="[TEST] 모임", place="[TEST] 가상 공원",
                         date_from=meetup_day(), date_to=meetup_day(13), duration_minutes=60, preference="weekday_evening"))
    meetups.update(user, row["id"], "rsvp", "yes")
    meetups.update(user, row["id"], "fix", row["slots"][0]["id"])
    preserved = ("consultation_mode_changed", "consultation_joined", "neighborhood_shared", "neighborhood_unshared",
                 "feed_liked", "feed_unliked", "feed_comment_created", "feed_comment_deleted", "class_photo_uploaded",
                 "class_photo_face_decided", "class_photo_published", "feed_face_decided")
    with seeded_db.begin() as connection:
        event_ids = [connection.scalar(text("INSERT INTO events(org_id,actor_type,action) "
                    "VALUES (:org,'system',:action) RETURNING id"), {"org": seed.ORG, "action": action}) for action in preserved]
        for kind, subject in (("feed_comment", "feed_post"), ("photo_face_candidate", "feed_photo")):
            connection.execute(text("INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,subject_type,subject_id) "
                "VALUES (:org,:user,:kind,'[TEST] 보존',:kind,:subject,:id)"),
                {"org": seed.ORG, "user": seed.PARENT, "kind": kind, "subject": subject, "id": uuid4()})
        original = request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                           {"id": seed.REQUEST_COUGH}).mappings().one())
        other = meetups.create(user, seed.CLASS_STAR, MeetupIn(title="[TEST] 다른 모임", place="[TEST] 가상 공원",
                               date_from=meetup_day(), date_to=meetup_day(13), duration_minutes=60, preference="weekday_evening"))
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("UPDATE class_meetups SET fixed_slot_id=:slot WHERE id=:id"),
                               {"id": row["id"], "slot": other["slots"][0]["id"]})
    command.downgrade(alembic_config, "0028")
    seeded_db.dispose()
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT to_regclass('public.class_meetups')")) is None
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind LIKE 'class_meetup_%'")) == 0
        assert tuple(connection.scalars(text("SELECT action FROM events WHERE id=ANY(:ids) ORDER BY id"),
                                       {"ids": event_ids})) == preserved
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind IN ('feed_comment','photo_face_candidate')")) == 2
        assert request_snapshot(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                       {"id": seed.REQUEST_COUGH}).mappings().one()) == original
    command.upgrade(alembic_config, "head")
    seeded_db.dispose()
    with seeded_db.begin() as connection:
        seed_demo(connection)
        assert tuple(connection.scalar(text("SELECT dismissal_times FROM classrooms WHERE id=:id"),
                                       {"id": seed.CLASS_STAR})) == seed.DISMISSAL_TIMES
        assert dict(catalog(connection)) == HEAD_CATALOG


def test_0030_missed_migration_round_trip_preserves_feed_and_enforces_organization(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        original = [dict(p) for p in connection.execute(text("SELECT * FROM feed_posts ORDER BY id")).mappings()]
        connection.execute(text("""
            INSERT INTO class_missed_reads(org_id,classroom_id,guardian_id,read_at,cache_key,summary)
            VALUES (:org,:class,:user,clock_timestamp(),'[TEST] last','["[TEST] 하나","[TEST] 둘","[TEST] 셋"]')
        """), {"org": seed.ORG, "class": seed.CLASS_STAR, "user": seed.PARENT})
        foreign = connection.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("UPDATE class_missed_reads SET org_id=:org"), {"org": foreign})
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("UPDATE class_missed_reads SET summary='[]'"))
        connection.execute(text("""UPDATE class_missed_reads SET summary='["[TEST] 한 줄"]'"""))
        read_at = connection.scalar(text("SELECT read_at FROM class_missed_reads"))
    command.downgrade(alembic_config, "0072")
    with seeded_db.begin() as connection:
        assert connection.execute(text("SELECT read_at,cache_key,summary FROM class_missed_reads")).one() == (read_at, "", None)
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(text("""UPDATE class_missed_reads SET summary='["[TEST] 한 줄"]'"""))
    command.downgrade(alembic_config, "0029")
    seeded_db.dispose()
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT to_regclass('public.class_missed_reads')")) is None
        assert [dict(p) for p in connection.execute(text("SELECT * FROM feed_posts ORDER BY id")).mappings()] == original
    command.upgrade(alembic_config, "head")
    seeded_db.dispose()
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM class_missed_reads")) == 0
        assert dict(catalog(connection)) == HEAD_CATALOG


def test_0031_bus_migration_scope_constraints_and_downgrade_preserves_children(seeded_db, alembic_config):
    from db.seeds.demo import seed_demo
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM bus_stops WHERE route_id=:route"), {"route": seed.BUS_ROUTE}) == 6
        seed_demo(c, write_media=False)
        assert c.scalar(text("SELECT count(*) FROM bus_stops WHERE route_id=:route"), {"route": seed.BUS_ROUTE}) == 6
        assert c.scalar(text("SELECT count(*) FROM bus_stop_children")) == 6
        org = uuid4()
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 외부')"), {"id": org})
        with pytest.raises(IntegrityError), c.begin_nested():
            c.execute(text("INSERT INTO bus_stops(org_id,route_id,stop_order,name,latitude,longitude) "
                "VALUES (:org,:route,7,'[TEST] 외부',0,0)"), {"org": org, "route": seed.BUS_ROUTE})
        run = c.scalar(text("INSERT INTO bus_runs(org_id,route_id,direction,teacher_id) "
            "VALUES (:org,:route,'inbound',:teacher) RETURNING id"),
            {"org": seed.ORG, "route": seed.BUS_ROUTE, "teacher": seed.TEACHER})
        for sql, values in (
            ("INSERT INTO bus_runs(org_id,route_id,direction,teacher_id) VALUES (:org,:route,'outbound',:teacher)",
             {"org": seed.ORG, "route": seed.BUS_ROUTE, "teacher": seed.TEACHER}),
            ("INSERT INTO bus_positions(org_id,run_id,latitude,longitude) VALUES (:org,:run,0,0)", {"org": org, "run": run}),
            ("INSERT INTO bus_positions(org_id,run_id,latitude,longitude) VALUES (:org,:run,91,0)", {"org": seed.ORG, "run": run}),
            ("UPDATE bus_runs SET status='ended' WHERE id=:id", {"id": run}),
        ):
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text(sql), values)
        original = c.scalar(text("SELECT count(*) FROM children"))
        event_id = c.scalar(text("INSERT INTO events(org_id,actor_type,action) "
            "VALUES (:org,'system','class_meetup_created') RETURNING id"), {"org": seed.ORG})
    command.downgrade(alembic_config, "0030")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT to_regclass('public.bus_routes')")) is None
        assert c.scalar(text("SELECT count(*) FROM children")) == original
        assert c.scalar(text("SELECT action FROM events WHERE id=:id"), {"id": event_id}) == "class_meetup_created"
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        assert c.scalar(text("SELECT count(*) FROM bus_routes")) == 0


def test_0068_bus_schedules_constraints_and_downgrade_keeps_runs(seeded_db, alembic_config):
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM bus_schedules WHERE enabled")) == 2
        run = c.scalar(text("INSERT INTO bus_runs(org_id,route_id,direction,teacher_id) "
            "VALUES (:org,:route,'inbound',:teacher) RETURNING id"),
            {"org": seed.ORG, "route": seed.BUS_ROUTE, "teacher": seed.TEACHER})
        for sql in ("UPDATE bus_schedules SET weekdays='{0}'", "UPDATE bus_schedules SET weekdays='{}'",
                    "UPDATE bus_runs SET schedule_id=(SELECT min(id::text)::uuid FROM bus_schedules)",
                    "UPDATE bus_runs SET progress=-1"):
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text(sql))
    command.downgrade(alembic_config, "0067")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT to_regclass('public.bus_schedules')")) is None
        assert c.scalar(text("SELECT count(*) FROM bus_runs WHERE id=:id"), {"id": run}) == 1
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        assert c.scalar(text("SELECT schedule_id FROM bus_runs WHERE id=:id"), {"id": run}) is None


def test_0069_already_sent_photos_keep_only_children_seen_in_faces(seeded_db, alembic_config):
    """[TEST] 이미 보낸 사진은 그때 규칙(얼굴로 나온 아이만)으로 채워서, 머지해도 받는 집이 넓어지지 않아요(영민 #767)."""
    command.downgrade(alembic_config, "0068")
    ids = {}
    with seeded_db.begin() as c:
        for name, status, children in (("sent", "published", (seed.CHILD, None)), ("ready", "ready", (seed.CHILD, None)),
                                       ("faceless", "published", ())):
            ids[name] = c.scalar(text("""INSERT INTO class_photos(org_id,classroom_id,uploaded_by,taken_on,storage_path,
                media_type,size_bytes,sha256,status) VALUES (:org,:room,:teacher,'2026-12-01',:path,'image/jpeg',1,:sha,:status)
                RETURNING id"""), {"org": seed.ORG, "room": seed.CLASS_STAR, "teacher": seed.TEACHER,
                                   "path": f"[TEST]-{name}.jpg", "sha": "0" * 64, "status": status})
            for child in children:  # 하늘 + 아무도 정하지 않은 모르는 얼굴
                c.execute(text("""INSERT INTO class_photo_faces(org_id,photo_id,box,det,decision,child_id)
                    VALUES (:org,:photo,'[0,0,1,1]',1,:decision,:child)"""),
                    {"org": seed.ORG, "photo": ids[name], "decision": "auto" if child else "unknown", "child": child})
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        saved = dict(c.execute(text("SELECT id,sent_audience FROM class_photos WHERE id=ANY(:ids)"),
                               {"ids": list(ids.values())}).all())
    assert saved == {ids["sent"]: [seed.CHILD], ids["ready"]: None, ids["faceless"]: None}
    command.downgrade(alembic_config, "0068")
    command.upgrade(alembic_config, "head")


def test_0070_org_events_constraints_and_downgrade_drops_only_the_table(seeded_db, alembic_config):
    """[TEST] 원 일정은 같은 원의 자료·사람으로만, 같은 자료·날짜·이름은 하나만 둬요. 되돌리면 이 표만 빠져요."""
    insert = text("INSERT INTO org_events(org_id,document_id,title,date,end_date,confirmed_by) "
                  "VALUES (:org,:doc,:title,:day,:end,:who)")
    with seeded_db.begin() as c:
        doc = c.scalar(text("SELECT min(id::text)::uuid FROM documents WHERE org_id=:org"), {"org": seed.ORG})
        ok = {"org": seed.ORG, "doc": doc, "title": "[TEST] 행사", "day": "2026-12-18", "end": None, "who": seed.DIRECTOR}
        c.execute(insert, ok)
        for bad in ({}, {"title": " "}, {"day": "2026-12-19", "end": "2026-12-18"},
                    {"day": "2026-12-19", "doc": uuid4()}, {"day": "2026-12-19", "who": uuid4()}):
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(insert, ok | bad)
        documents = c.scalar(text("SELECT count(*) FROM documents"))
    command.downgrade(alembic_config, "0069")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT to_regclass('public.org_events')")) is None
        assert c.scalar(text("SELECT count(*) FROM documents")) == documents
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG


def test_0072_display_title_leaves_old_documents_empty_and_downgrades(seeded_db, alembic_config):
    """[TEST] 이미 있던 자료의 공통 제목은 비워 둬요(채우면 학부모에게 파일 이름이 다시 보여요). 되돌리면 이 칸만 빠져요."""
    titles = text("SELECT id,title FROM documents ORDER BY id")
    with seeded_db.connect() as c:
        before = c.execute(titles).all()
    command.downgrade(alembic_config, "0071")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG | {"tables": 71, "foreign_keys": 162, "columns": 699}
        assert before and c.execute(titles).all() == before
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG and c.execute(titles).all() == before
        assert c.scalar(text("SELECT count(*) FROM documents WHERE display_title IS NOT NULL")) == 0


def test_0074_menu_book_rows_and_downgrade_removes_only_menu_reading(seeded_db, alembic_config):
    """[TEST] 한 자료의 날짜·끼니는 한 줄이고, 확인한 줄에는 사람이 있어야 해요. 되돌리면 장부와 자료 읽기 배정만 빠져요."""
    dispatch = text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,trace_id,classroom_id)
        VALUES (:org,gen_random_uuid(),1,1,:kind,'schedule',:kind,:doc,'[TEST]',:room)""")
    row = text("""INSERT INTO menu_book(org_id,document_id,day,meal,status,confirmed_by,confirmed_at)
        VALUES (:org,:doc,:day,:meal,:status,:who,CASE WHEN CAST(:who AS uuid) IS NULL THEN NULL ELSE now() END)""")
    base = dict(org=seed.ORG, doc=seed.MENU, day="2026-12-14", meal="점심", status="pending", who=None)
    with seeded_db.begin() as c:
        c.execute(dispatch, dict(org=seed.ORG, kind="menu_read", doc=str(seed.MENU), room=None))
        c.execute(dispatch, dict(org=seed.ORG, kind="event_check", doc=str(seed.NOTICE), room=seed.CLASS_STAR))
        c.execute(row, base)
    wrong = [(row, base), (row, base | dict(meal="")), (row, base | dict(day=None)),
             (row, base | dict(meal="오전 간식", status="confirmed")),
             (dispatch, dict(org=seed.ORG, kind="event_check", doc=str(seed.NOTICE), room=None))]
    for statement, values in wrong:
        with pytest.raises(IntegrityError), seeded_db.begin() as c:
            c.execute(statement, values)
    command.downgrade(alembic_config, "0073")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG | {"tables": 71, "foreign_keys": 162, "columns": 700}
        assert c.scalars(text("SELECT source_kind FROM agent_dispatch")).all() == ["event_check"]
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG


def test_0075_document_questions_and_safe_downgrade(seeded_db, alembic_config):
    """[TEST] 되돌리는 차례(반이 빈 줄 치우기 → 코드 되돌리기)를 그대로 해 봐요. 아직 안 고른 새 자료는 옛 방식대로 세우고,
    고른 자료와 반별 행사 점검은 그대로 남아요. 다시 올리면 처음과 같아요."""
    dispatch = text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,trace_id,classroom_id)
        VALUES (:org,gen_random_uuid(),1,1,:kind,'schedule',:kind,:doc,'[TEST]',:room) RETURNING id""")
    check = text("""INSERT INTO event_checks(org_id,classroom_id,dispatch_id,event_key,facts,conflicts,source_version,choice,resolved_at)
        VALUES (:org,:room,:job,:key,CAST(:facts AS jsonb),'[{"what": "재롱잔치", "closed": false}]',1,:choice,
                CASE WHEN CAST(:done AS boolean) THEN now() END)""")

    def facts(new, old):
        return json.dumps([dict(side="new", document_id=str(new)), dict(side="old", document_id=str(old))])

    with seeded_db.begin() as c:
        c.execute(text("UPDATE documents SET status='active'"))
        job = c.scalar(dispatch, dict(org=seed.ORG, kind="doc_compare", doc=str(seed.NOTICE), room=None))
        event = c.scalar(dispatch, dict(org=seed.ORG, kind="event_check", doc=str(seed.NOTICE), room=seed.CLASS_STAR))
        base = dict(org=seed.ORG, room=None, job=job, key="열림", facts=facts(seed.NOTICE, seed.MENU), choice=None, done=False)
        c.execute(check, base)
        c.execute(check, base | dict(key="고름", facts=facts(seed.MENU, seed.NOTICE), choice="both", done=True))
        c.execute(check, base | dict(room=seed.CLASS_STAR, job=event, key="재롱잔치"))
    for wrong in (base, base | dict(key="고르다 맘", choice="new"), base | dict(key="빈 결정", done=True), base | dict(key="없는 배정", job=uuid4()),
                  base | dict(key="반별", room=seed.CLASS_STAR, job=event, choice="new", done=True)):
        with pytest.raises(IntegrityError), seeded_db.begin() as c:
            c.execute(check, wrong)
    command.downgrade(alembic_config, "0074")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG | {"tables": 75, "foreign_keys": 166, "columns": 725}
        assert c.scalars(text("SELECT event_key FROM event_checks")).all() == ["재롱잔치"]
        assert c.scalars(text("SELECT source_kind FROM agent_dispatch")).all() == ["event_check"]
        assert c.scalars(text("SELECT id FROM documents WHERE status='conflict_pending'")).all() == [seed.NOTICE]
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG


def test_0076_unconfirmed_events_leave_before_the_old_code_returns(seeded_db, alembic_config):
    """[TEST] 확인한 줄에는 사람이 있어야 해요. 되돌리면 확인 안 한 줄부터 빠져서 옛 코드가 확인한 일정으로 읽지 않아요."""
    row = text("""INSERT INTO org_events(org_id,document_id,title,date,closed,status,confirmed_by,confirmed_at)
        VALUES (:org,:doc,:title,'2026-12-25',true,:status,:who,CASE WHEN CAST(:who AS uuid) IS NULL THEN NULL ELSE now() END)""")
    base = dict(org=seed.ORG, doc=seed.NOTICE, title="[TEST] 휴원", status="pending", who=None)
    with seeded_db.begin() as c:
        c.execute(row, base)
        c.execute(row, base)  # 확인 전 줄은 끝날만 다른 것이 또 있을 수 있어요
        c.execute(row, base | dict(status="confirmed", who=seed.DIRECTOR))
        c.execute(row, base | dict(status="replaced", who=seed.DIRECTOR))
        c.execute(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,trace_id)
            VALUES (:org,gen_random_uuid(),1,1,'event_read','schedule','event_read',:doc,'[TEST]')"""), dict(org=seed.ORG, doc=str(seed.NOTICE)))
    for wrong in (dict(status="confirmed"), dict(status="confirmed", who=seed.DIRECTOR), dict(status="읽음"), dict(who=uuid4())):
        with pytest.raises(IntegrityError), seeded_db.begin() as c:
            c.execute(row, base | wrong)
    command.downgrade(alembic_config, "0075")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG | {"tables": 75, "foreign_keys": 167, "columns": 726}
        assert c.execute(text("SELECT title,confirmed_by FROM org_events")).all() == [("[TEST] 휴원", seed.DIRECTOR)]
        assert not c.scalar(text("SELECT count(*) FROM agent_dispatch"))
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        assert c.execute(text("SELECT status,kind FROM org_events")).all() == [("confirmed", "period")]


def test_0032_signup_constraints_tokens_and_round_trip(seeded_db, alembic_config, monkeypatch):
    from app import backend
    from app.core.account_auth import current_account, issue_account_token
    from app.core.auth import issue_token
    from app.core.errors import ApiError
    from app.modules.accounts import accounts
    from app.core import users
    from fastapi import Request
    from fastapi.security import HTTPAuthorizationCredentials

    command.downgrade(alembic_config, "0031")
    before_dump = schema_dump()
    with seeded_db.connect() as c:
        original_user = dict(c.execute(text("SELECT * FROM users WHERE id=:id"), {"id": seed.TEACHER}).mappings().one())
        original_children = c.scalar(text("SELECT count(*) FROM children"))
    command.upgrade(alembic_config, "head")
    account_id, other_account, member_id, directory_id, invite_id = (uuid4() for _ in range(5))
    other_org = uuid4()
    with seeded_db.begin() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        c.execute(text("INSERT INTO accounts(id,phone,display_name,password_hash) "
                       "VALUES (:id,'01000000001','[가상] 가입자',:hash)"),
                  {"id": account_id, "hash": PasswordHasher().hash("[TEST] password")})
        c.execute(text("INSERT INTO accounts(id,phone,display_name,kakao_id) "
                       "VALUES (:id,'01000000002','[가상] 카카오 가입자','[TEST] kakao')"), {"id": other_account})
        c.execute(text("INSERT INTO users(id,org_id,role,display_name,account_id) "
                       "VALUES (:id,:org,'teacher','[가상] 계정 소속',:account)"),
                  {"id": member_id, "org": seed.ORG, "account": account_id})
        c.execute(text("INSERT INTO org_directory(id,source,source_code,name,kind) "
                       "VALUES (:id,'virtual','[TEST] directory','[가상] 원','private_kindergarten')"), {"id": directory_id})
        c.execute(text("UPDATE organizations SET directory_id=:directory,verified_method='mock' WHERE id=:org"),
                  {"directory": directory_id, "org": seed.ORG})
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[가상] 다른 원')"), {"id": other_org})
        c.execute(text("UPDATE children SET birth_date='2022-01-02' WHERE id=:id"), {"id": seed.CHILD})
        c.execute(text("INSERT INTO phone_verifications(phone,purpose,code_hash,expires_at) "
                       "VALUES ('01000000001','signup','[TEST] hash',now()+interval '5 minutes')"))
        c.execute(text("INSERT INTO invites(id,org_id,kind,phone,child_id,relation,code_hash,expires_at,created_by) "
                       "VALUES (:id,:org,'guardian','01000000001',:child,'mother','[TEST] guardian',now()+interval '7 days',:teacher)"),
                  {"id": invite_id, "org": seed.ORG, "child": seed.CHILD, "teacher": seed.TEACHER})
        c.execute(text("INSERT INTO join_requests(org_id,invite_id,account_id,child_id,relation) "
                       "VALUES (:org,:invite,:account,:child,'mother')"),
                  {"org": seed.ORG, "invite": invite_id, "account": account_id, "child": seed.CHILD})
        params = {"account": account_id, "other": other_account, "member": member_id, "org": seed.ORG,
                  "outside": other_org, "directory": directory_id, "invite": invite_id}
        invalid = (
            "UPDATE accounts SET phone='01100000001' WHERE id=:account",
            "UPDATE accounts SET phone=NULL WHERE id=:account",
            "UPDATE accounts SET password_hash=NULL WHERE id=:account",
            "UPDATE accounts SET phone='01000000002' WHERE id=:account",
            "UPDATE accounts SET kakao_id='[TEST] kakao' WHERE id=:account",
            "UPDATE users SET account_id=NULL WHERE id=:member",
            "UPDATE users SET login_id=NULL WHERE id='" + str(seed.TEACHER) + "'",
            "INSERT INTO users(org_id,role,display_name,account_id) VALUES (:org,'teacher','[가상] 중복',:account)",
            "UPDATE organizations SET directory_id=:directory WHERE id=:outside",
            "UPDATE organizations SET verified_method='unknown' WHERE id=:org",
            "UPDATE org_directory SET source='unknown' WHERE id=:directory",
            "UPDATE org_directory SET kind='unknown' WHERE id=:directory",
            "UPDATE invites SET org_id=:outside WHERE id=:invite",
            "UPDATE invites SET kind='teacher' WHERE id=:invite",
            "UPDATE invites SET relation=NULL WHERE id=:invite",
            "UPDATE invites SET child_id=NULL WHERE id=:invite",
            "UPDATE invites SET relation='unknown' WHERE id=:invite",
            "UPDATE invites SET phone='wrong' WHERE id=:invite",
            "UPDATE join_requests SET org_id=:outside WHERE invite_id=:invite",
            "UPDATE join_requests SET decided_by='" + str(seed.NEIGHBORHOOD_PARENT) + "' WHERE invite_id=:invite",
            "UPDATE join_requests SET status='unknown' WHERE invite_id=:invite",
            "INSERT INTO join_requests(org_id,invite_id,account_id,child_id,relation) "
                "SELECT org_id,invite_id,account_id,child_id,relation FROM join_requests WHERE invite_id=:invite",
            "UPDATE phone_verifications SET attempts=6",
            "UPDATE phone_verifications SET purpose='unknown'",
        )
        for sql in invalid:
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text(sql), params)
        # 다른 역할은 허용하고, 비활성 계정은 탈퇴용 NULL 자격 정보를 허용해요.
        c.execute(text("INSERT INTO users(org_id,role,display_name,account_id) "
                       "VALUES (:org,'parent','[가상] 보호자 소속',:account)"), params)
        c.execute(text("INSERT INTO accounts(display_name,is_active) VALUES ('탈퇴한 사용자',false)"))
        c.execute(text("INSERT INTO invites(org_id,kind,phone,code_hash,expires_at,created_by) "
                       "VALUES (:org,'teacher','01000000002','[TEST] teacher',now()+interval '7 days',:teacher)"),
                  {"org": seed.ORG, "teacher": seed.TEACHER})
        old_event = c.scalar(text("INSERT INTO events(org_id,actor_type,action) "
                                 "VALUES (:org,'system','created') RETURNING id"), {"org": seed.ORG})
        revision = __import__("importlib").import_module("apps.api.migrations.versions.0032_accounts_signup")
        for action in revision.NEW_ACTIONS.replace("'", "").split(","):
            c.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action)"),
                      {"org": seed.ORG, "action": action.strip()})
        for kind in ("join_requested", "new_card"):
            c.execute(text("INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key) "
                           "VALUES (:org,:teacher,:kind,'[TEST]',:kind)"),
                      {"org": seed.ORG, "teacher": seed.TEACHER, "kind": kind})

    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "users", users)
    person = accounts.get_account(account_id)
    assert person.phone == '01000000001' and person.password_hash.startswith('$argon2id$')
    assert accounts.get_account(uuid4()) is None
    member = users.get_user(member_id)
    assert member.account_id == account_id and member.login_id is None and member.password_hash is None
    for token in (issue_account_token(person), issue_token(member)):
        cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        assert current_account(Request({"type": "http"}), cred).id == account_id
    with seeded_db.begin() as c:
        c.execute(text("UPDATE accounts SET token_version=1 WHERE id=:id"), {"id": account_id})
    with pytest.raises(ApiError) as error:
        current_account(Request({"type": "http"}), HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=issue_account_token(person)))
    assert error.value.status == 401

    command.downgrade(alembic_config, "0031")
    seeded_db.dispose()
    assert schema_dump() == before_dump
    with seeded_db.connect() as c:
        assert dict(c.execute(text("SELECT * FROM users WHERE id=:id"), {"id": seed.TEACHER}).mappings().one()) == original_user
        assert c.scalar(text("SELECT count(*) FROM children")) == original_children
        assert c.scalar(text("SELECT count(*) FROM events WHERE id=:id"), {"id": old_event}) == 1
        assert c.scalar(text("SELECT count(*) FROM events WHERE action IN (" + revision.NEW_ACTIONS + ")")) == 0
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='join_requested'")) == 0
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='new_card'")) == 1
        assert c.scalar(text("SELECT is_active FROM users WHERE id=:id"), {"id": member_id}) is False
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        assert c.scalar(text("SELECT count(*) FROM accounts")) == 0


def test_0034_erases_previously_deleted_content_and_photo_training(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0033")
    ids = {"org": seed.ORG, "post": seed.demo_id("e02"), "photo": seed.demo_id("f02"), "live": seed.demo_id("e01"),
           "parent": seed.PARENT, "teacher": seed.TEACHER, "class": seed.CLASS_STAR, "child": seed.CHILD,
           "record": uuid4(), "face": uuid4(), "comment": uuid4(), "removed": uuid4(), "kept": uuid4()}
    with seeded_db.begin() as c:
        c.execute(text("UPDATE feed_posts SET deleted_at=now() WHERE id=:post"), ids)
        c.execute(text("""INSERT INTO feed_comments(id,org_id,post_id,author_id,body,deleted_at) VALUES
            (:comment,:org,:post,:parent,'[TEST] 글과 함께 삭제',NULL),
            (:removed,:org,:live,:parent,'[TEST] 댓글만 삭제','2026-12-01 00:00:00+00'),
            (:kept,:org,:live,:parent,'[TEST] 유지',NULL)"""), ids)
        c.execute(text("INSERT INTO feed_likes(org_id,post_id,user_id) VALUES (:org,:post,:parent)"), ids)
        c.execute(text("""INSERT INTO daily_records(id,org_id,classroom_id,child_id,note_date,author_id,body,deleted_at)
            VALUES (:record,:org,:class,:child,current_date,:teacher,'[TEST] 기록',now())"""), ids)
        c.execute(text("""INSERT INTO class_photo_faces(id,org_id,feed_photo_id,child_id,box,det,embedding,decision)
            VALUES (:face,:org,:photo,:child,'[0,0,1,1]',1,:e,'auto')"""), {**ids, "e": bytes(2048)})
        c.execute(text("""INSERT INTO face_gallery(org_id,child_id,embedding,source,source_face_id)
            VALUES (:org,:child,:e,'confirmed',:face)"""), {**ids, "e": bytes(2048)})
        assert c.scalar(text("SELECT count(*) FROM feed_photo_children WHERE photo_id=:photo"), ids)
    command.upgrade(alembic_config, "0034")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT body FROM feed_posts WHERE id=:post AND deleted_at IS NOT NULL"), ids) == "(지운 글)"
        assert c.scalar(text("SELECT body FROM daily_records WHERE id=:record AND deleted_at IS NOT NULL"), ids) == ""
        assert c.scalar(text("""SELECT count(*) FROM feed_comments WHERE id IN (:comment,:removed)
            AND body='(지운 글)' AND deleted_at IS NOT NULL"""), ids) == 2
        assert c.scalar(text("SELECT deleted_at='2026-12-01 00:00:00+00' FROM feed_comments WHERE id=:removed"), ids)
        assert c.scalar(text("SELECT body FROM feed_comments WHERE id=:kept AND deleted_at IS NULL"), ids) == "[TEST] 유지"
        assert c.scalar(text("SELECT body FROM feed_posts WHERE id=:live AND deleted_at IS NULL"), ids) != "(지운 글)"
        for table, condition in (("feed_likes", "post_id=:post"), ("feed_photo_children", "photo_id=:photo"),
                                 ("feed_photos", "id=:photo"), ("class_photo_faces", "id=:face"),
                                 ("face_gallery", "source_face_id=:face")):
            assert c.scalar(text(f"SELECT count(*) FROM {table} WHERE {condition}"), ids) == 0


def test_0071_care_undone_notice_and_downgrade_removes_only_that_kind(seeded_db, alembic_config):
    """[TEST] 완료를 되돌렸다는 알림 종류를 받아요. 되돌리면 그 알림만 지우고 종류 목록을 앞 판으로 돌려요."""
    insert = text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key)
        VALUES (:org,:user,:kind,'[TEST]',:key)""")
    with seeded_db.begin() as c:
        c.execute(insert, {"org": seed.ORG, "user": seed.PARENT, "kind": "care_undone", "key": "[TEST] 0071"})
        c.execute(insert, {"org": seed.ORG, "user": seed.PARENT, "kind": "care_handled", "key": "[TEST] 0071 keep"})
    command.downgrade(alembic_config, "0070")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='care_undone'")) == 0
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key='[TEST] 0071 keep'")) == 1
    with pytest.raises(IntegrityError), seeded_db.begin() as c:
        c.execute(insert, {"org": seed.ORG, "user": seed.PARENT, "kind": "care_undone", "key": "[TEST] 0071 again"})
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert dict(catalog(c)) == HEAD_CATALOG


def test_org_notice_kind_upgrade_downgrade(seeded_db, alembic_config):
    """[TEST] 새 알림이 든 채로 내려도 이전 제약을 복원하고 다시 올릴 수 있어요."""
    from app.mock import seed
    with seeded_db.begin() as c:
        c.execute(text("INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,deliver_after) "
                       "VALUES (:org,:uid,'org_post','[TEST]','[TEST] org notice',now())"),
                  {"org": seed.ORG, "uid": seed.PARENT})
    command.downgrade(alembic_config, "0076")
    with seeded_db.connect() as c:
        assert not c.scalar(text("SELECT count(*) FROM notifications WHERE kind='org_post'"))
    command.upgrade(alembic_config, "0077")
    with seeded_db.begin() as c:
        c.execute(text("INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,deliver_after) "
                       "VALUES (:org,:uid,'org_post','[TEST]','[TEST] org notice',now())"),
                  {"org": seed.ORG, "uid": seed.PARENT})


def test_comment_replies_upgrade_downgrade_keeps_comments(seeded_db, alembic_config):
    """[TEST] 0078: 있던 댓글은 원댓글이 되고, 내리면 답글은 보통 댓글로 남아요. 행이 없어져도 남의 답글은 남아요."""
    from app.mock import seed
    command.downgrade(alembic_config, "0077")
    args = {"org": seed.ORG, "user": seed.PARENT}
    with seeded_db.begin() as c:
        args["post"] = c.scalar(text("INSERT INTO feed_posts(org_id,lane,author_id,body) VALUES (:org,'org',:user,'[TEST]') RETURNING id"), args)
        args["old"] = c.scalar(text("INSERT INTO feed_comments(org_id,post_id,author_id,body) VALUES (:org,:post,:user,'[TEST] 옛 댓글') RETURNING id"), args)
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as c:
        assert c.execute(text("SELECT parent_id,reply_to_id FROM feed_comments WHERE id=:old"), args).one() == (None, None)
        args["reply"] = c.scalar(text("""INSERT INTO feed_comments(org_id,post_id,author_id,body,parent_id,reply_to_id)
            VALUES (:org,:post,:user,'[TEST] 답글',:old,:old) RETURNING id"""), args)
        c.execute(text("INSERT INTO feed_comment_likes(org_id,comment_id,user_id) VALUES (:org,:old,:user)"), args)
    with pytest.raises(IntegrityError), seeded_db.begin() as c:
        c.execute(text("INSERT INTO feed_comment_likes(org_id,comment_id,user_id) VALUES (:org,:old,:user)"), args)
    with pytest.raises(IntegrityError), seeded_db.begin() as c:  # 누른 사람과 원이 어긋나면 막아요.
        c.execute(text("INSERT INTO feed_comment_likes(org_id,comment_id,user_id) VALUES (:org,:reply,:other)"),
                  {**args, "other": seed.NEIGHBORHOOD_PARENT})
    command.downgrade(alembic_config, "0077")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM feed_comments WHERE id IN (:old,:reply)"), args) == 2
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as c:
        assert dict(catalog(c)) == HEAD_CATALOG
        c.execute(text("UPDATE feed_comments SET parent_id=:old,reply_to_id=:old WHERE id=:reply"), args)
        c.execute(text("DELETE FROM feed_comments WHERE id=:old"), args)
        assert c.execute(text("SELECT parent_id,reply_to_id FROM feed_comments WHERE id=:reply"), args).one() == (None, None)


def test_org_phone_upgrade_downgrade(seeded_db, alembic_config):
    """[TEST] 적어 둔 번호가 있어도 내렸다가 다시 올릴 수 있어요."""
    with seeded_db.begin() as c:
        c.execute(text("UPDATE organizations SET phone='02-1234-5678'"))
    command.downgrade(alembic_config, "0078")
    command.upgrade(alembic_config, "0079")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM organizations WHERE phone IS NOT NULL")) == 0
