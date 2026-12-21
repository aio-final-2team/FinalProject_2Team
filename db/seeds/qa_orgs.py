"""기존 시드를 임시 표에서 재사용해 QA 원을 만들어요. 공개 표·기존 QA 행은 덮지 않아요."""

from db.seeds.pii import seed_text

import json
import logging
import os
import re
from uuid import UUID

from argon2 import PasswordHasher
from sqlalchemy import text

from app.core.pii_fields import codec_row
from app.core import media
from app.core.consultation_video import new_room
from app.core.config import settings
from app.core.consents import required_items
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from app.modules.documents import embedding
from db.seeds.demo import seed_demo
from db.seeds.documents import seed_documents
from db.seeds.memories import seed_memories
from db.seeds.fill import fill_existing
from db.seeds.consultations import seed_consultations
from db.seeds.daily_records import seed_daily_records
from db.seeds.history import CLASS_FILES, FEED_FILES, photo_bytes, seed_history
from db.seeds.photos import seed_photos

# FK 자식부터. 요청의 source_note_id 때문에 requests를 daily_notes보다 먼저 지워요.
# A 배정·검토(0036·0037)는 원 안의 작업 기록이라 지우기만 하고 복제하지 않아요.
DELETE_ORDER = tuple("ai_eval_scores ai_runs access_logs daily_note_sent_versions daily_note_revisions "
                     "agent_holds agent_reviews event_checks agent_dispatch join_requests invites bus_run_alerts bus_positions bus_runs bus_stop_children bus_stops bus_routes "
                     "class_missed_reads class_meetup_rsvps class_meetup_slots class_meetups "
                     "saved_answer_sources saved_answers notifications events approvals card_evidence "
                     "consultation_notes consultation_bookings consultation_slots memories memory_rules cards request_messages requests "
                     "daily_notes daily_note_inputs daily_records growth_videos feed_likes feed_comments "
                     "face_gallery class_photo_faces class_photos "
                     "feed_photo_children feed_photos feed_posts meal_photos "
                     "document_classrooms document_chunks documents staff_busy_blocks rooms child_guardians children "
                     "classroom_staff user_consents user_settings users classrooms".split())
# 원을 지운 기록(purged_orgs)은 원이 사라진 뒤에도 남는 장부라 지우기 목록에 넣지 않아요.
KEPT_TABLES = ("purged_orgs",)
INSERT_ORDER = tuple("organizations classrooms users user_consents user_settings classroom_staff children "
                     "child_guardians rooms staff_busy_blocks documents document_chunks document_classrooms requests "
                     "request_messages cards card_evidence approvals consultation_slots consultation_bookings consultation_notes memories "
                     "memory_rules saved_answers saved_answer_sources daily_note_inputs daily_notes daily_records "
                     "events notifications feed_posts feed_photos feed_photo_children meal_photos growth_videos feed_likes feed_comments "
                     "class_photos class_photo_faces face_gallery "
                     "bus_routes bus_stops bus_stop_children bus_runs bus_positions bus_run_alerts "
                     "class_meetups class_meetup_slots class_meetup_rsvps class_missed_reads invites join_requests".split())

UUID_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def signup_accounts(connection, org_id):
    """이 원에서 실제 가입한 계정만 잠가요. 초대만 받은 번호의 계정은 건드리지 않아요."""
    return list(connection.scalars(text("""SELECT a.id FROM accounts a WHERE a.id IN (
        SELECT account_id FROM users WHERE org_id=:org UNION
        SELECT account_id FROM join_requests WHERE org_id=:org UNION
        SELECT used_by_account FROM invites WHERE org_id=:org) ORDER BY a.id FOR UPDATE"""), {"org": org_id}))


def remove_signup_orphans(connection, account_ids):
    from db.seeds.pii import phone_lookup, phone_value
    for account_id in account_ids:
        phone = connection.scalar(text("""DELETE FROM accounts a WHERE id=:id
            AND NOT EXISTS(SELECT 1 FROM users WHERE account_id=a.id)
            AND NOT EXISTS(SELECT 1 FROM join_requests WHERE account_id=a.id)
            AND NOT EXISTS(SELECT 1 FROM invites WHERE used_by_account=a.id) RETURNING phone"""), {"id": account_id})
        if phone:
            column, value = phone_lookup(connection, phone_value(connection, phone), "phone_verifications")
            connection.execute(text(f"DELETE FROM phone_verifications WHERE {column}=:phone"), {"phone": value})


def template(connection):
    # LIKE는 FK·트리거를 복사하지 않아요. IDENTITY 시퀀스는 임시 표 전용으로 새로 생겨요.
    # savepoint rollback으로 임시 표·시퀀스·search_path를 함께 복원해 풀 연결에도 남기지 않아요.
    point = connection.begin_nested()
    separated = bool(os.getenv("DB_APP_URL")) and os.getenv("DB_PROCESS_ROLE") != "migration"
    try:
        if separated:
            connection.execute(text("SELECT pii_admin.prepare_qa_locations()"))
        for table in INSERT_ORDER:
            if separated and table in ("bus_runs", "bus_positions"):
                continue
            connection.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"))
            if connection.scalar(text("""SELECT data_type='uuid' FROM information_schema.columns
                WHERE table_schema='public' AND table_name=:table AND column_name='id'"""), {"table": table}):
                # 자동 UUID도 원본 표별 삽입 순서에서 고정해 reset 뒤 연결이 같아요.
                connection.execute(text(f"CREATE TEMP SEQUENCE qa_{table}_ids"))
                connection.execute(text(f"ALTER TABLE pg_temp.{table} ALTER id SET DEFAULT "
                                        f"md5('qa-source:{table}:' || nextval('pg_temp.qa_{table}_ids'))::uuid"))
        connection.execute(text("SET LOCAL search_path=pg_temp,public"))
        # 명단은 공용이라 임시 원 견본에 복제하지 않아요. 실제 QA 원을 채운 뒤 각각 연결해요.
        seed_demo(connection, write_media=False, signup_data=False)
        for seeder in (seed_documents, seed_memories, seed_consultations, seed_daily_records):
            seeder(connection)
        # 지난 2주 자료는 되돌린 날 기준으로 새로 만들어요. 보호자 요청 날짜도 오늘에 맞춰요.
        seed_history(connection, write_media=False, relative_requests=True)
        originals = {row.content: row for row in connection.execute(seed_text(connection, """
            SELECT content,embedding,embedding_model,embedding_version FROM public.document_chunks
            WHERE org_id=:demo AND embedding IS NOT NULL AND embedding_version=:version AND embedding_model=:model
        """, reads=('document_chunks.content',)), {'demo': seed.ORG, 'version': embedding.VERSION, 'model': embedding.MODEL})}
        for row in connection.execute(seed_text(connection, 'SELECT id,content FROM pg_temp.document_chunks',
                                                 reads=('document_chunks.content',))):
            original = originals.get(row.content)
            if original is not None:
                connection.execute(text("""UPDATE pg_temp.document_chunks SET embedding=CAST(:embedding AS vector),
                    embedding_model=:model,embedding_version=:version,pii_search_restore=NULL WHERE id=:id"""),
                    dict(id=row.id, embedding=original.embedding, model=original.embedding_model, version=original.embedding_version))
        # 같은 자료는 한 번만 채우고 다섯 원에 복사해요. 공개 표를 fill_missing에 넘기지 않아요.
        embedding.fill_missing(connection)
        return {table: [dict(row) for row in connection.execute(text(f"SELECT * FROM pg_temp.{table} WHERE " +
                ("id=:org" if table == "organizations" else "org_id=:org")), {"org": seed.ORG}).mappings()]
                for table in INSERT_ORDER}
    finally:
        point.rollback()


def lock(connection, org):
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"qa-sandbox:{qa_id(org['tag'], seed.ORG)}"})


def copy_rows(connection, org, source, password_hash=None, *, generate_ids=False):
    tag = org["tag"]
    integer_base = (next(i for i, row in enumerate(QA_ORGS) if row["tag"] == tag) + 1) * 10**12

    def convert(value, key=""):
        if isinstance(value, bytes):
            return value
        if isinstance(value, UUID):
            return str(qa_id(tag, value))
        if isinstance(value, dict):
            # 버스 도착 기록처럼 ID가 키인 값도 같이 바꿔요.
            return {convert(k) if isinstance(k, str) else k: convert(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [convert(v) for v in value]
        if type(value) is int and (key == "id" or key.endswith("_id")):
            return integer_base + value
        if isinstance(value, str):
            return UUID_PATTERN.sub(lambda match: str(qa_id(tag, match[0])), value)
        return value

    fixed = []
    for table in INSERT_ORDER:
        rows = []
        for original in source.get(table, []):
            row = convert(codec_row(original, table, decrypting=True))
            if table == "organizations":
                row["name"] = org["name"]
                row["region"] = f"가상동네:{tag}"
            if table == "users":
                row.update(login_id=tag + "." + original["login_id"], password_hash=password_hash)
            if table == "consultation_bookings" and row["mode"] == "video":
                row["video_room"] = new_room()
            for key in ("client_request_id", "dedupe_key"):
                if row.get(key):
                    row[key] = tag + ":" + row[key]
            if table in ("feed_photos", "class_photos"):
                data = photo_bytes(original["id"]) or seed.feed_photo(original["id"])
                metadata = media.inspect(data)
                row["storage_path"] = f"{row['id']}.{metadata['extension']}"
                if not media.path(row["storage_path"]).is_file():
                    media.save(data, metadata, field="media.class_photo" if table == "class_photos" else "media.feed_photo", file_id=row["id"])
            if table == "class_meetups" and row["fixed_slot_id"]:
                # 모임과 확정 후보는 서로 참조해요. 열린 모임으로 넣고 후보를 넣은 뒤 확정해요.
                fixed.append({"id": row["id"], "slot": row["fixed_slot_id"]})
                row.update(status="open", fixed_slot_id=None)
            if table == "face_gallery" and original["source_face_id"] is None:
                from uuid import uuid5, NAMESPACE_URL
                row["id"] = str(uuid5(NAMESPACE_URL, f"{row['org_id']}:{row['child_id']}:{row['source']}"))
            rows.append({"row": json.dumps(codec_row(row, table), default=lambda value: "\\x" + value.hex() if isinstance(value, bytes) else str(value))})
        if rows and os.getenv("DB_APP_URL") and os.getenv("DB_PROCESS_ROLE") != "migration" and table == "bus_runs":
            connection.execute(text("SELECT pii_admin.insert_qa_bus_run(CAST(:row AS jsonb))"), rows)
            continue
        if rows:
            conflict = "ON CONFLICT (id) DO NOTHING" if table == "organizations" else ""
            identity = "USER" if generate_ids else "SYSTEM"
            connection.execute(text(f"INSERT INTO public.{table} OVERRIDING {identity} VALUE "
                f"SELECT * FROM jsonb_populate_record(NULL::public.{table},CAST(:row AS jsonb)) "
                f"{conflict}"), rows)
        if table == "class_meetup_slots" and fixed:
            connection.execute(text("UPDATE public.class_meetups SET status='fixed',fixed_slot_id=:slot WHERE id=:id"), fixed)


def populate(connection, org, source):
    tag = org["tag"]
    password_hash = PasswordHasher().hash(settings.qa_password)
    copy_rows(connection, org, source, password_hash)
    photos(connection, org)
    # 가입·초대 중간 상태는 계정이 원 밖 표라 견본 복사 대신 원마다 직접 넣어요.
    from db.seeds.signup_states import seed_signup_states
    seed_signup_states(connection, org, password_hash)
    return {table: connection.scalar(text(f"SELECT count(*) FROM public.{table} WHERE org_id=:org"),
            {"org": qa_id(tag, seed.ORG)}) for table in ("users", "children", "documents")}


def fill_legacy_history(connection, org, source):
    """지난 2주 자료 도입 전 QA 원에만 사진과 알림장을 한 번 복사해요. 지운 글·사진도 기존 자료로 세요."""
    tag = org["tag"]
    org_id = qa_id(tag, seed.ORG)
    posts = {p["post_id"] for p in source["feed_photos"] if p["id"] in FEED_FILES}
    if connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM feed_posts WHERE org_id=:org AND id=ANY(:posts))
            OR EXISTS (SELECT 1 FROM class_photos WHERE org_id=:org AND id=ANY(:photos))
            OR EXISTS (SELECT 1 FROM events WHERE org_id=:org AND detail->>'withdrawn'='true')
    """), {"org": org_id, "posts": [qa_id(tag, key) for key in posts], "photos": [qa_id(tag, key) for key in CLASS_FILES]}):
        return
    roster = set(connection.execute(text("SELECT id,classroom_id FROM children WHERE org_id=:org AND is_virtual"),
                                    {"org": org_id}))
    if not all((qa_id(tag, c["id"]), qa_id(tag, c["classroom_id"])) in roster for c in seed.CHILDREN):
        return
    # 사람이 만든 초안이 하나라도 있으면 그 반·날짜는 통째로 제외해요. 기존 알림도 재발송하지 않아요.
    used = set(connection.execute(text("SELECT classroom_id,note_date FROM daily_note_inputs WHERE org_id=:org"),
                                  {"org": org_id}))
    inputs = {i["id"]: i for i in source["daily_note_inputs"]
              if (qa_id(tag, i["classroom_id"]), i["note_date"]) not in used}
    notes = {n["id"]: n for n in source["daily_notes"] if n["input_id"] in inputs}
    copy_rows(connection, org, {
        "daily_note_inputs": inputs.values(), "daily_notes": notes.values(),
        "cards": [c for c in source["cards"] if c["subject_type"] == "daily_note_batch" and c["subject_id"] in inputs],
        "events": [e for e in source["events"] if e["daily_note_id"] in notes],
        "feed_posts": [p for p in source["feed_posts"] if p["id"] in posts],
        "feed_photos": [p for p in source["feed_photos"] if p["id"] in FEED_FILES],
        "feed_photo_children": [r for r in source["feed_photo_children"] if r["photo_id"] in FEED_FILES],
        "class_photos": source["class_photos"], "class_photo_faces": source["class_photo_faces"],
    }, generate_ids=True)


def photos(connection, org):
    """프로필·급식 사진 행을 채우고 파일을 써요. 0021 전에 만든 QA 원도 다음 기동 때 채워져요."""
    seed_photos(connection, qa_id(org["tag"], seed.ORG), lambda child_id: qa_id(org["tag"], child_id))
    from db.seeds.neighborhood import seed_neighborhood
    seed_neighborhood(connection, qa_id(org["tag"], seed.ORG), lambda value: qa_id(org["tag"], value),
                      region=f"가상동네:{org['tag']}", name=org["name"] + " 이웃원", prefix=org["tag"] + ".",
                      password=settings.qa_password)
    from db.seeds.org_directory import seed_org_directory
    seed_org_directory(connection)


def consents(connection, org):
    """약관 판이 바뀌어도 이미 만든 QA 원 시드 계정이 새 판 동의를 갖게 해요. 없는 행만 더하고,
    가입 흐름으로 들어온 계정(account_id 있음)은 스스로 동의하게 둬요."""
    for role in ("parent", "teacher", "director"):
        for item in required_items(role):
            connection.execute(text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
                SELECT org_id,id,:item,:version FROM users WHERE org_id=:org AND role=:role AND account_id IS NULL
                ON CONFLICT DO NOTHING"""),
                {"org": qa_id(org["tag"], seed.ORG), "role": role, "item": item, "version": CONSENT_VERSION})


def seed_qa_orgs(connection):
    if not settings.qa_tools:
        return
    if not settings.qa_password:
        logging.getLogger("yuchion.api").info("QA_PASSWORD가 비어 있어 QA 원 시드를 건너뛰어요")
        return
    source = None
    for org in QA_ORGS:
        lock(connection, org)
        if connection.scalar(text("SELECT EXISTS(SELECT 1 FROM organizations WHERE id=:id)"),
                             {"id": qa_id(org["tag"], seed.ORG)}):
            photos(connection, org)
            consents(connection, org)
            fill_existing(connection, org, qa_password=settings.qa_password)
            continue
        if source is None:
            source = template(connection)
        populate(connection, org, source)


if __name__ == "__main__":
    with transaction() as connection:
        seed_qa_orgs(connection)
