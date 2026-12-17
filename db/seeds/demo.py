"""가상 원·계정·반·아이·상담실과 알림장용 식단·보호자 요청 22개.

저장소 루트에서 PYTHONPATH=apps/api python -m db.seeds.demo 로 실행한다.
모의 seed의 고정 ID를 함께 쓰고, 옛 단색 피드 사진 외의 기존 행은 덮어쓰지 않는다.
출처 PR #262 roster_c4.json(가상): 별빛반 18명도 app.mock.seed에서 함께 읽는다.
출처 PR #269 guardian_requests.json(가상): 20개 요청·16명 보호자도 같은 시드를 쓴다.
"""

import argparse
from datetime import datetime

from argon2 import PasswordHasher
from db.seeds.pii import seed_text
from sqlalchemy import text


from db.seeds.pii import name_value
from app.core.db import transaction
from app.core.constants import CONSENT_VERSION
from app.core.consents import required_items
from app.core.schedule import KST
from app.mock import seed


def seed_demo(connection, *, refresh_note_requests=False, write_media=True, signup_data=True):
    connection.execute(text("""
        INSERT INTO organizations (id, name, is_virtual)
        VALUES (:id, '가상 햇살유치원', true) ON CONFLICT DO NOTHING
    """), {"id": seed.ORG})
    for classroom, age in zip(seed.CLASSROOMS, (4, 5), strict=True):
        connection.execute(text("""
            INSERT INTO classrooms (id, org_id, name, age_group, school_year)
            VALUES (:id, :org_id, :name, :age, 2026) ON CONFLICT DO NOTHING
        """), {**classroom, "org_id": seed.ORG, "age": age})
    if connection.scalar(text("SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                              "WHERE table_schema='public' AND table_name='classrooms' AND column_name='dismissal_times')")):
        connection.execute(text("UPDATE classrooms SET dismissal_times=:times WHERE org_id=:org "
                                "AND id=ANY(:ids) AND dismissal_times='{}'::time[]"),
                           {"org": seed.ORG, "ids": [c["id"] for c in seed.CLASSROOMS], "times": list(seed.DISMISSAL_TIMES)})
    password_hash = PasswordHasher().hash(seed.DEMO_PASSWORD)
    for user in seed.USERS:
        connection.execute(text("""
            INSERT INTO users (id, org_id, role, login_id, display_name, password_hash)
            VALUES (:id, :org_id, :role, :login_id, :display_name, :password_hash)
            ON CONFLICT DO NOTHING
        """), {**user, "display_name": name_value(connection, user["display_name"], "users.display_name"),
               "org_id": seed.ORG, "password_hash": password_hash})
    if connection.scalar(text("SELECT to_regclass('public.user_consents') IS NOT NULL")):
        for user in seed.USERS:
            for item in required_items(user["role"]):
                connection.execute(text("""
                    INSERT INTO user_consents(org_id,user_id,item,terms_version)
                    VALUES (:org,:user,:item,:version) ON CONFLICT DO NOTHING
                """), {"org": seed.ORG, "user": user["id"], "item": item, "version": CONSENT_VERSION})
    for assignment in seed.CLASSROOM_STAFF:
        connection.execute(text("""
            INSERT INTO classroom_staff (classroom_id, org_id, user_id, valid_from, valid_to)
            VALUES (:classroom_id, :org_id, :user_id, :valid_from, :valid_to) ON CONFLICT DO NOTHING
        """), {**assignment, "org_id": seed.ORG})
    has_feed = connection.scalar(text("SELECT to_regclass('public.feed_posts') IS NOT NULL"))
    # 퇴소 작업(withdraw_child)을 거친 아이에게는 보호자 연결·태그된 사진을 다시 넣지 않아요.
    withdrawn = set(connection.scalars(text("""
        SELECT (detail->>'child_id')::uuid FROM events
        WHERE org_id=:org AND action='photo_scope_changed' AND detail->>'withdrawn'='true'
    """), {"org": seed.ORG}))
    for child in seed.CHILDREN:
        connection.execute(text("""
            INSERT INTO children (id, org_id, classroom_id, display_name, is_virtual)
            VALUES (:id, :org_id, :classroom_id, :display_name, true) ON CONFLICT DO NOTHING
        """), {**child, "display_name": name_value(connection, child["display_name"], "children.display_name"), "org_id": seed.ORG})
        for guardian in [] if child["id"] in withdrawn else child["guardian_ids"]:
            connection.execute(text("""
                INSERT INTO child_guardians (child_id, org_id, user_id, relation)
                VALUES (:child_id, :org_id, :user_id, :relation) ON CONFLICT DO NOTHING
            """), {"child_id": child["id"], "org_id": seed.ORG, "user_id": guardian,
                   "relation": seed.GUARDIAN_RELATIONS.get((child["id"], guardian), "other")})
    from db.seeds.org_directory import seed_birth_dates, seed_org_directory
    seed_birth_dates(connection)
    if signup_data:
        seed_org_directory(connection)
    if connection.scalar(text("SELECT to_regclass('public.bus_routes') IS NOT NULL")):
        connection.execute(text("INSERT INTO bus_routes(id,org_id,name) VALUES (:id,:org,'시연 버스(가상)') ON CONFLICT DO NOTHING"),
                           {"id": seed.BUS_ROUTE, "org": seed.ORG})
        for stop in seed.BUS_STOPS:
            connection.execute(text("INSERT INTO bus_stops(id,org_id,route_id,stop_order,name,latitude,longitude) "
                "VALUES (:id,:org,:route,:stop_order,:name,:latitude,:longitude) ON CONFLICT DO NOTHING"),
                stop | {"org": seed.ORG, "route": seed.BUS_ROUTE})
        for (child_id, direction), stop_id in seed.BUS_ASSIGNMENTS.items():
            connection.execute(text("INSERT INTO bus_stop_children(org_id,child_id,stop_id,direction) "
                "VALUES (:org,:child,:stop,:direction) ON CONFLICT DO NOTHING"),
                {"org": seed.ORG, "child": child_id, "stop": stop_id, "direction": direction})
    for room in seed.ROOMS:
        connection.execute(text("""
            INSERT INTO rooms (id, org_id, name) VALUES (:id, :org_id, :name) ON CONFLICT DO NOTHING
        """), {**room, "org_id": seed.ORG})
    seed_busy_blocks(connection)
    for document_id, title, kind, status, content in seed.DEMO_DOCUMENTS:
        connection.execute(seed_text(connection, """
            INSERT INTO documents (id,org_id,title,doc_type,source,status,ingest_status,content_sha256)
            VALUES (:id,:org,:title,:kind,'virtual',:status,'succeeded',:sha) ON CONFLICT DO NOTHING
        """, writes={'title': 'documents.title'}), {"id": document_id, "org": seed.ORG, "title": title, "kind": kind,
               "status": status, "sha": f"demo:{document_id}"})
        connection.execute(seed_text(connection, """
            INSERT INTO document_chunks (document_id,org_id,chunk_index,content)
            VALUES (:id,:org,0,:content) ON CONFLICT DO NOTHING
        """, writes={'content': 'document_chunks.content'}), {"id": document_id, "org": seed.ORG, "content": content})
    for request in seed.DEMO_NOTE_REQUESTS:
        connection.execute(seed_text(connection, """
            INSERT INTO requests (id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,created_at)
            VALUES (:id,:org,:class,:child_id,:requester_id,:key,:type,:title,:body,:now)
            ON CONFLICT (id) DO UPDATE SET title=coalesce(requests.title, EXCLUDED.title)
        """, writes={'body': 'requests.body', 'title': 'requests.title'}), {**request, "title": request["body"], "org": seed.ORG, "class": seed.CLASS_STAR, "key": f"demo:{request['id']}",
               "now": request.get("created_at", datetime.now(KST))})
        # 이전 데모 DB에도 첫 보호자 메시지를 한 번만 채워요. 이미 있는 대화는 덮어쓰지 않아요.
        message_values = connection.execute(seed_text(connection, """
            SELECT r.id,r.org_id,r.requester_id,r.body,r.created_at FROM requests r
            WHERE r.id=:id AND r.org_id=:org AND NOT EXISTS (
                SELECT 1 FROM request_messages m WHERE (m.request_id,m.org_id)=(r.id,r.org_id)
                  AND m.sender_type='user' AND m.sender_id=r.requester_id)
        """, reads=('requests.body',)), {"id": request["id"], "org": seed.ORG}).mappings().all()
        for msg in message_values:
            connection.execute(seed_text(connection, """
                INSERT INTO request_messages(request_id,org_id,sender_type,sender_id,body,created_at)
                VALUES (:id,:org_id,'user',:requester_id,:body,:created_at)
            """, writes={'body': 'request_messages.body'}), dict(msg))
    if refresh_note_requests:
        now = datetime.now(KST)
        latest = max(r["created_at"].astimezone(KST).date() for r in seed.DEMO_NOTE_REQUESTS if "created_at" in r)
        shift = now.date() - latest
        # 고정 fixture 날짜 사이 간격·시각은 유지하고, 날짜 없는 두 예시는 현재 시각을 쓴다.
        refreshed = [{"org": seed.ORG, "id": r["id"],
                      "now": r["created_at"].astimezone(KST) + shift if "created_at" in r else now}
                     for r in seed.DEMO_NOTE_REQUESTS]
        # 명시한 날짜 갱신은 최초 보호자 메시지도 맞춰요. 재실행해도 같은 행만 고쳐요.
        connection.execute(text("""
            UPDATE request_messages SET created_at=:now WHERE id=(
                SELECT m.id FROM request_messages m JOIN requests r
                  ON (r.id,r.org_id)=(m.request_id,m.org_id)
                WHERE r.id=:id AND r.org_id=:org AND m.sender_type='user' AND m.sender_id=r.requester_id
                ORDER BY m.id LIMIT 1)
        """), refreshed)
        connection.execute(text("""
            UPDATE requests SET created_at=:now
            WHERE org_id=:org AND id=:id
        """), refreshed)

    if has_feed:
        seed_feed(connection, withdrawn, write_media=write_media)
    if connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='feed_posts' AND column_name='share_neighborhood')""")):
        from db.seeds.neighborhood import seed_neighborhood
        seed_neighborhood(connection)
    from db.seeds.photos import seed_photos

    seed_photos(connection, write_media=write_media)


def seed_busy_blocks(connection, convert=lambda value: value):
    for block in seed.demo_busy_blocks():
        connection.execute(text("""
            INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            SELECT :org_id,:user_id,tstzrange(:start,:end,'[)'),:kind
            WHERE EXISTS (SELECT 1 FROM users WHERE org_id=:org_id AND id=:user_id AND is_active)
              AND NOT EXISTS (SELECT 1 FROM staff_busy_blocks WHERE org_id=:org_id AND user_id=:user_id
              AND period && tstzrange(:start,:end,'[)'))
              AND NOT EXISTS (SELECT 1 FROM consultation_bookings WHERE org_id=:org_id AND teacher_id=:user_id
                AND status='confirmed' AND period && tstzrange(:start,:end,'[)'))
        """), {**block, **block["period"], "org_id": convert(seed.ORG), "user_id": convert(block["user_id"])})


def seed_feed(connection, withdrawn=frozenset(), *, write_media=True):
    from app.core import media

    has_neighborhood = connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='feed_posts' AND column_name='share_neighborhood')"""))
    for post in seed.FEED_POSTS:
        if post.get("share_neighborhood") and not has_neighborhood:
            continue
        columns, values = (",share_neighborhood", ",:share_neighborhood") if has_neighborhood else ("", "")
        connection.scalar(seed_text(connection, f"""
            INSERT INTO feed_posts(id,org_id,lane,classroom_id,author_id,body,created_at{columns})
            VALUES (:id,:org,:lane,:classroom_id,:author_id,:body,:now{values}) ON CONFLICT DO NOTHING RETURNING id
        """, writes={'body': 'feed_posts.body'}), {"share_neighborhood": False, **post, "org": seed.ORG, "now": seed.FEED_CREATED_AT})
    legacy_sha = media.inspect(seed.feed_png())["sha256"]
    for photo_id, post_id, tags in seed.FEED_PHOTOS:
        # 작성자가 지운 시드 글과 퇴소한 아이가 태그된 사진은 기동 때도 복원하지 않아요.
        if withdrawn.intersection(tags):
            continue
        data = seed.feed_photo(photo_id)
        metadata = media.inspect(data)
        values = {**metadata, "id": photo_id, "org": seed.ORG, "post": post_id,
                  "path": f"{photo_id}.{metadata['extension']}", "now": seed.FEED_CREATED_AT, "legacy_sha": legacy_sha}
        inserted = connection.scalar(text("""
            INSERT INTO feed_photos(id,org_id,post_id,storage_path,media_type,size_bytes,sha256,created_at)
            SELECT :id,:org,:post,:path,:media_type,:size_bytes,:sha256,:now
            FROM feed_posts WHERE id=:post AND org_id=:org AND deleted_at IS NULL
            ON CONFLICT DO NOTHING RETURNING id
        """), values)
        if inserted:
            for child_id in tags:
                connection.execute(text("""
                    INSERT INTO feed_photo_children(org_id,photo_id,child_id) VALUES (:org,:photo,:child)
                """), {"org": seed.ORG, "photo": photo_id, "child": child_id})
        upgraded = connection.scalar(text("""
            UPDATE feed_photos p SET storage_path=:path, media_type=:media_type, size_bytes=:size_bytes, sha256=:sha256
            FROM feed_posts f WHERE (f.id,f.org_id)=(p.post_id,p.org_id)
              AND p.id=:id AND p.org_id=:org AND f.deleted_at IS NULL AND p.sha256=:legacy_sha RETURNING p.id
        """), values)
        active = connection.scalar(text("""
            SELECT p.storage_path FROM feed_photos p JOIN feed_posts f ON (f.id,f.org_id)=(p.post_id,p.org_id)
            WHERE p.id=:id AND p.org_id=:org AND f.deleted_at IS NULL AND p.sha256=:sha256
        """), {"id": photo_id, "org": seed.ORG, "sha256": metadata["sha256"]})
        if write_media and active and (upgraded or not media.path(active).is_file()):
            media.save(data, metadata, field="media.feed_photo", file_id=photo_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="가상 원 데모 시드")
    parser.add_argument("--refresh-note-requests", action="store_true",
                        help="가상 요청의 날짜 간격을 유지하며 가장 늦은 fixture 날짜를 오늘로 옮겨요")
    args = parser.parse_args()
    with transaction() as connection:
        seed_demo(connection, refresh_note_requests=args.refresh_note_requests)
        from db.seeds.consultations import seed_consultations
        seed_consultations(connection)
        from db.seeds.daily_records import seed_daily_records
        seed_daily_records(connection)
    print(f"가상 원 시드 완료: 계정 {len(seed.USERS)}개, 비밀번호 demo1234 (이미 있는 행은 유지)")
