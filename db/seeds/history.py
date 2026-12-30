"""'써 온 원'처럼 보이게 지난 2주 자료를 채워요: 보낸 알림장·반 사진·소식 글·요청·상담·모임·버스.

저장소 루트에서 PYTHONPATH=apps/api python -m db.seeds.history 로 실행해요(demo → documents → memories 다음).
날짜는 실행한 날(KST) 기준이고 주말·공휴일은 등원일에서 빼요. 오늘 알림장은 만들지 않아요.
ID가 고정이라 다시 실행해도 늘지 않고, 이미 있는 행·지운 글은 건드리지 않아요.
글은 data/fixtures/kg-demo-01/history/, 사진은 data/fixtures/virtual_photos/(모두 AI로 만든 가상 사진)에서 읽어요.
"""

import json
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from uuid import UUID, uuid5

import numpy as np
from sqlalchemy import text

from app.modules.documents.menu_book import note_menu
from agents.photos import faces, quality
from app.core import media
from app.core.class_photos import pack, seed_gallery, unpack
from app.core.constants import CARE_REQUEST_TYPES, notification_title
from app.core.schedule import KST, due_at, school_day
from app.mock import seed
from app.modules.requests.events import record, set_status

DATA = seed.fixtures_dir() / "history"
NOTES = json.loads((DATA / "notes.json").read_text())["days"]
COMMUNITY = json.loads((DATA / "community.json").read_text())
USERS = {user["login_id"]: user for user in seed.USERS}
CHILDREN = {child["display_name"]: child for child in seed.CHILDREN}
CLASSES = {"star": (seed.CLASS_STAR, seed.TEACHER), "sun": (seed.CLASS_SUN, seed.TEACHER_OTHER)}
SENT = "status='sent',attempts=1,sent_at=deliver_after,next_attempt_at=deliver_after"


def hid(*parts):
    return uuid5(seed.ORG, "history:" + ":".join(str(part) for part in parts))


def school_days(on, count, step=-1):
    """on 앞(step=-1)이나 뒤(step=1)의 등원일을 가까운 날부터 돌려줘요. on은 넣지 않아요."""
    days, day = [], on
    while len(days) < count:
        day += timedelta(days=step)
        if school_day(day):
            days.append(day)
    return days


def at(day, clock):
    hour, minute = (int(part) for part in clock.split(":"))
    return datetime.combine(day, time(hour, minute), KST)


@lru_cache(maxsize=1)
def manifest():
    rows = faces.fixture_manifest()["photos"]
    return {row["file"]: [UUID(child["child_id"]) for child in row["children"]] for row in rows}


def solo(name, index):
    """그 아이 혼자 나온 가상 사진의 index번째 파일이에요."""
    child = CHILDREN[name]["id"]
    return sorted(file for file, children in manifest().items()
                  if file.startswith(("scenes/solo-", "sun/scenes/sun-solo-")) and children == [child])[index]


def post_files(post):
    return [solo(name, index) for name, index in post.get("shots", [])] + post.get("files", [])


# QA 원 복사가 원본 ID로 사진 파일을 다시 찾아요. 그래서 사진 ID는 날짜와 상관없이 고정이에요.
FEED_FILES = {hid("feed-photo", post["key"], index): file
              for post in COMMUNITY["posts"] for index, file in enumerate(post_files(post))}
CLASS_FILES = {hid("class-photo", key, file): file
               for key, groups in COMMUNITY["class_photos"].items() for group in groups for file in group["files"]}


@lru_cache(maxsize=None)
def analyzed(file):
    """사진 한 장의 형식·흐림 점수·얼굴. QA 원을 되돌릴 때마다 다시 계산하지 않게 기억해 둬요."""
    data = (faces.FIXTURE_DIR / file).read_bytes()
    return data, media.inspect(data), quality.blur_score(data), faces.fixture_faces(data)


def photo_bytes(photo_id):
    """이 시드가 넣은 소식·반 사진의 원본이에요. 다른 사진이면 None이에요."""
    file = FEED_FILES.get(photo_id) or CLASS_FILES.get(photo_id)
    return (faces.FIXTURE_DIR / file).read_bytes() if file else None


def guardians(connection, child_id):
    return list(connection.scalars(text("""
        SELECT g.user_id FROM child_guardians g JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
        WHERE g.org_id=:org AND g.child_id=:child AND u.role='parent' AND u.is_active ORDER BY g.user_id
    """), {"org": seed.ORG, "child": child_id}))


def notify(connection, recipient, kind, key, when, *, body=None, subject=None, subject_type="daily_note",
           read=None):
    """앱 안 알림 한 줄. 지난 일이라 이미 전달된 상태로 넣고 밖으로 보내지 않아요."""
    connection.execute(text("""
        INSERT INTO notifications(org_id,recipient_id,subject_type,subject_id,kind,title,body,dedupe_key,
                                  status,attempts,deliver_after,created_at,sent_at,next_attempt_at,read_at)
        SELECT :org,:recipient,CASE WHEN CAST(:subject AS uuid) IS NULL THEN NULL ELSE :subject_type END,:subject,
               :kind,:title,:body,:key,'sent',1,:when,:when,:when,:when,:read
        WHERE EXISTS (SELECT 1 FROM users WHERE id=:recipient AND org_id=:org)
        ON CONFLICT (dedupe_key) DO NOTHING
    """), {"org": seed.ORG, "recipient": recipient, "kind": kind, "title": notification_title(kind), "body": body,
           "key": key, "when": when, "subject": subject, "subject_type": subject_type, "read": read})


def log(connection, actor, action, when, **detail):
    connection.execute(text("""
        INSERT INTO events(org_id,actor_type,actor_id,action,detail,created_at)
        VALUES (:org,:kind,:actor,:action,CAST(:detail AS jsonb),:when)
    """), {"org": seed.ORG, "kind": "user" if actor else "system", "actor": actor, "action": action,
           "detail": json.dumps({"is_virtual": True, **detail}), "when": when})


def seed_class_photos(connection, days, write_media):
    gallery = {}
    for child_id, _, embedding in seed_gallery():
        gallery.setdefault(child_id, []).append(unpack(embedding))
    roster = {child["id"]: child["classroom_id"] for child in seed.CHILDREN}
    for key, groups in COMMUNITY["class_photos"].items():
        classroom, teacher = CLASSES[key]
        for group in groups:
            day, review, added = days[group["day"]], group.get("review", 0), []
            for file in group["files"]:
                data, metadata, score, found = analyzed(file)
                photo_id, taken = hid("class-photo", key, file), at(day, "15:10")
                status = "blurry" if score < quality.BLUR_THRESHOLD else group["status"]
                published = at(day, "16:30") if status == "published" else None
                if not connection.scalar(text("""
                    INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,
                        size_bytes,sha256,blur_score,status,published_by,published_at,created_at)
                    VALUES (:id,:org,:class,:teacher,:day,:path,:media_type,:size_bytes,:sha256,:score,:status,
                        CASE WHEN CAST(:published AS timestamptz) IS NULL THEN NULL ELSE :teacher END,:published,:taken)
                    ON CONFLICT DO NOTHING RETURNING id
                """), {**metadata, "id": photo_id, "org": seed.ORG, "class": classroom, "teacher": teacher, "day": day,
                       "path": f"{photo_id}.{metadata['extension']}", "score": score, "status": status,
                       "published": published, "taken": taken}):
                    continue
                added.append(str(photo_id))
                if write_media:
                    media.save(data, metadata, file_id=photo_id)
                # 정답표의 우리 반 아이를 얼굴마다 가장 닮은 순서로 하나씩 붙여요. 남은 얼굴은 '모르는 얼굴'이에요.
                names = [child for child in manifest()[file] if roster.get(child) == classroom and child in gallery]
                pairs = sorted(((float((np.asarray(gallery[child]) @ face.emb).max()), index, child)
                                for index, face in enumerate(found) for child in names), reverse=True)
                matched = {}
                for _, index, child in pairs:
                    if index not in matched and child not in matched.values():
                        matched[index] = child
                for index, face in enumerate(found):
                    child = matched.get(index)
                    # 아직 안 보낸 날의 몇 장은 선생님이 직접 정하는 '확인할 얼굴'로 남겨요.
                    ask = review > 0 and child is not None and index == min(matched)
                    connection.execute(text("""
                        INSERT INTO class_photo_faces(id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
                        VALUES (:id,:org,:photo,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child)
                    """), {"id": hid("face", photo_id, index), "org": seed.ORG, "photo": photo_id,
                           "box": json.dumps(face.box), "det": face.det, "embedding": pack(face.emb) if child and not ask else None,
                           "decision": "ambiguous" if ask else "auto" if child else "unknown",
                           "candidates": json.dumps([{"child_id": str(child), "percent": 46}] if ask else []),
                           "child": None if ask else child})
                review -= bool(matched)
            # 지난날 보낸 사진은 이미 보낸 사진과 같이 얼굴로 나온 아이만 받는 아이로 남겨요(0069).
            connection.execute(text("""UPDATE class_photos p SET sent_audience=ARRAY(SELECT f.child_id FROM class_photo_faces f
                WHERE (f.photo_id,f.org_id)=(p.id,p.org_id) AND f.child_id IS NOT NULL ORDER BY f.child_id)
                WHERE p.id=ANY(CAST(:ids AS uuid[])) AND p.status='published'
                  AND EXISTS (SELECT 1 FROM class_photo_faces f WHERE (f.photo_id,f.org_id)=(p.id,p.org_id))"""),
                {"ids": added})
            if added:
                log(connection, teacher, "class_photo_uploaded", at(day, "15:10"), photo_ids=added)


def menu_line(connection, classroom, day, org=seed.ORG):
    menu = note_menu(connection, org, classroom, day)
    return menu and {"key": "meal", "label": "식사", "value": menu["text"],
                     "source": {"type": "document", "document_id": menu["document_id"], "document_title": menu["title"]}}


def seed_notes(connection, days, *, dated=None):
    present = set(connection.scalars(text("SELECT id FROM children WHERE org_id=:org"), {"org": seed.ORG}))
    left = set(connection.scalars(text("SELECT id FROM children WHERE org_id=:org AND withdrawn_at IS NOT NULL"),
                                  {"org": seed.ORG}))
    parents = {child["id"]: guardians(connection, child["id"]) for child in seed.CHILDREN if child["id"] in present}
    notes, events, notices = [], [], []
    for recent, day in enumerate(days):
        template = ((day.toordinal() - 1) // 7 * 5 + day.weekday()) % len(NOTES)
        for key, (classroom, teacher) in CLASSES.items():
            meal = menu_line(connection, classroom, day)
            plan, input_id = (dated[key][day.isoformat()] if dated else NOTES[template][key]), hid("input", key, day)
            children = [c for c in seed.CHILDREN if c["classroom_id"] == classroom and c["id"] in present]
            lines = plan["lines"]
            memos = {child["id"]: lines[(index + 7 * template) % len(lines)] for index, child in enumerate(children)
                     if child["id"] not in left} if not dated else {}
            if dated:
                memos = {c["id"]: plan["lines"][c["display_name"]] for c in children
                         if c["id"] not in left and c["display_name"] in plan["lines"]}
            cover = connection.scalar(text("""
                SELECT id FROM class_photos WHERE org_id=:org AND classroom_id=:class AND taken_on=:day
                  AND status='published' ORDER BY created_at,id LIMIT 1
            """), {"org": seed.ORG, "class": classroom, "day": day})
            # 대표 사진이 있는 날은 화면의 활동 묶음 입력과 같은 모양으로 넣어요.
            items = [{"title": title, "text": body, "sources": ["teacher"], "confirmed": True, "photo_ids": [],
                      "cover_photo_id": str(cover) if index == 0 else None}
                     for index, (title, body) in enumerate(plan["activities"])] if cover else []
            titled = "\n".join(f"{title}: {body}" for title, body in plan["activities"])
            plain = " ".join(body for _, body in plan["activities"])
            activities = titled if cover else plain
            written, confirmed, sent = at(day, "16:05"), at(day, "16:25"), at(day, "16:40")
            if not connection.scalar(text("""
                INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,activities,supplies,draft_status,
                    author_id,created_at,child_memos,activity_items)
                VALUES (:id,:org,:class,:day,:activities,:supplies,'succeeded',:teacher,:written,
                    CAST(:memos AS jsonb),CAST(:items AS jsonb))
                ON CONFLICT (classroom_id,note_date) DO NOTHING RETURNING id
            """), {"id": input_id, "org": seed.ORG, "class": classroom, "day": day, "activities": activities,
                   "supplies": plan["supplies"], "teacher": teacher, "written": written, "items": json.dumps(items),
                   "memos": json.dumps([{"child_id": str(k), "memo": v} for k, v in memos.items()])}):
                # 이 시드가 넣은 그대로인 입력이면 글도 메모도 없는 아이 것만 더 넣고, 사람이 만든 날은 손대지 않아요.
                saved = connection.execute(text("""
                    SELECT activities,child_memos,ARRAY(SELECT child_id FROM daily_notes
                        WHERE org_id=:org AND note_date=:day) AS noted
                    FROM daily_note_inputs WHERE id=:id AND org_id=:org AND author_id=:teacher AND created_at=:written
                      AND draft_status='succeeded' AND supplies=:supplies AND activities IN (:titled,:plain) FOR UPDATE
                """), {"id": input_id, "org": seed.ORG, "day": day, "teacher": teacher, "written": written,
                       "supplies": plan["supplies"], "titled": titled, "plain": plain}).mappings().one_or_none()
                if saved is None:
                    continue
                taken = set(saved["noted"]) | {UUID(memo["child_id"]) for memo in saved["child_memos"]}
                memos = {child: memo for child, memo in memos.items() if child not in taken}
                if not memos:
                    continue
                activities = saved["activities"]
                connection.execute(text("""UPDATE daily_note_inputs
                    SET child_memos=child_memos || CAST(:memos AS jsonb) WHERE id=:id AND org_id=:org"""),
                    {"id": input_id, "org": seed.ORG, "memos": json.dumps(
                        [{"child_id": str(k), "memo": v} for k, v in memos.items()])})
            connection.execute(text("""
                INSERT INTO cards(id,org_id,subject_type,subject_id,kind,status,assignee_id,draft,due_at,version,
                    created_at,updated_at,closed_at)
                VALUES (:id,:org,'daily_note_batch',:input,'daily_note','done',:teacher,'{"summary": "반 알림장 확인"}',
                    :due,2,:written,:sent,:sent) ON CONFLICT DO NOTHING
            """), {"id": hid("note-card", key, day), "org": seed.ORG, "input": input_id, "teacher": teacher,
                   "due": due_at(written, kind="daily_note"), "written": written, "sent": sent})
            common = [{"key": "day", "label": "오늘 하루", "value": activities, "source": {"type": "teacher_input"}}]
            if plan["supplies"] != "없음":
                common.append({"key": "supplies", "label": "준비물", "value": plan["supplies"],
                               "source": {"type": "teacher_input"}})
            if meal:
                common.append(meal)
            for index, child in enumerate(children):
                if child["id"] not in memos:
                    continue
                note_id = hid("note", child["id"], day)
                content = json.dumps({"items": common + [{"key": "child", "label": "아이 메모",
                    "value": memos[child["id"]], "source": {"type": "teacher_input"}}]}, ensure_ascii=False)
                notes.append({"id": note_id, "org": seed.ORG, "input": input_id, "child": child["id"], "day": day,
                              "content": content, "teacher": teacher, "confirmed": confirmed, "sent": sent,
                              "written": written, "checked": sent + timedelta(hours=2) if parents[child["id"]]
                              and plan["supplies"] != "없음" and (index + recent) % 3 else None})
                events += [{"org": seed.ORG, "note": note_id, "teacher": teacher, "action": action, "before": before,
                            "after": after, "when": when} for action, before, after, when in (
                    ("daily_note_confirmed", "draft", "ready", confirmed), ("daily_note_sent", "ready", "sent", sent))]
                # 어제 것은 반쯤 안 읽은 채로, 그 전 것은 읽은 것으로 둬요.
                notices += [{"org": seed.ORG, "recipient": parent, "note": note_id, "sent": sent,
                             "title": notification_title("note_sent"), "key": f"daily_note:{note_id}:{parent}",
                             "read": sent + timedelta(hours=3) if dated or recent or index % 2 else None}
                            for parent in parents[child["id"]]]
    # 한 번에 넣어 QA 원 되돌리기가 느려지지 않게 해요. 이력·알림은 방금 넣은 알림장에만 붙여요.
    if notes:
        connection.execute(text("""
            INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,content,ai_original,
                confirmed_by,confirmed_at,sent_at,created_at,supplies_checked_at)
            VALUES (:id,:org,:input,:child,:day,'sent',CAST(:content AS jsonb),CAST(:content AS jsonb),
                :teacher,:confirmed,:sent,:written,:checked)
            ON CONFLICT (child_id,note_date) DO NOTHING
        """), notes)
        connection.execute(text("""
            INSERT INTO events(org_id,daily_note_id,actor_type,actor_id,action,from_status,to_status,detail,created_at)
            SELECT :org,:note,'user',:teacher,:action,:before,:after,'{"is_virtual": true}',:when
            WHERE EXISTS (SELECT 1 FROM daily_notes WHERE id=:note)
        """), events)
    if notices:
        connection.execute(text("""
            INSERT INTO notifications(org_id,recipient_id,subject_type,subject_id,kind,title,dedupe_key,
                status,attempts,deliver_after,created_at,sent_at,next_attempt_at,read_at)
            SELECT :org,:recipient,'daily_note',:note,'note_sent',:title,:key,'sent',1,:sent,:sent,:sent,:sent,:read
            WHERE EXISTS (SELECT 1 FROM daily_notes WHERE id=:note) ON CONFLICT (dedupe_key) DO NOTHING
        """), notices)


def seed_feed(connection, now, write_media, *, posts=None):
    for number, post in enumerate(COMMUNITY["posts"] if posts is None else posts):
        post_id, author = hid("post", post["key"]), USERS[post["author"]]["id"]
        classroom = CLASSES[post["class"]][0] if post["class"] else None
        created = datetime.combine(now.date() - timedelta(days=post.get("days_ago", 0)),
                                   time(post["hour"], number * 7 % 60), KST)
        if post.get("date"):
            created = at(date.fromisoformat(post["date"]), post["time"])
        if not connection.scalar(text("""
            INSERT INTO feed_posts(id,org_id,lane,classroom_id,author_id,body,created_at)
            SELECT :id,:org,:lane,:class,:author,:body,:created
            WHERE EXISTS (SELECT 1 FROM users WHERE id=:author AND org_id=:org AND is_active)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"id": post_id, "org": seed.ORG, "lane": post["lane"], "class": classroom, "author": author,
               "body": post["body"], "created": created}):
            continue  # 작성자가 지운 글은 다시 살리지 않아요.
        scope = {child["id"] for child in seed.CHILDREN if classroom in (None, child["classroom_id"])}
        for index, file in enumerate(post_files(post)):
            data, metadata, _, _ = analyzed(file)
            photo_id = hid("feed-photo", post["key"], index)
            connection.execute(text("""
                INSERT INTO feed_photos(id,org_id,post_id,storage_path,media_type,size_bytes,sha256,created_at)
                VALUES (:id,:org,:post,:path,:media_type,:size_bytes,:sha256,:created)
            """), {**metadata, "id": photo_id, "org": seed.ORG, "post": post_id,
                   "path": f"{photo_id}.{metadata['extension']}", "created": created + timedelta(seconds=index)})
            # 성장 영상은 아이가 태그된 소식 사진만 세요. 아이마다 세 장 이상 걸리게 자료를 나눠 놨어요.
            connection.execute(text("""
                INSERT INTO feed_photo_children(org_id,photo_id,child_id)
                SELECT :org,:photo,id FROM children WHERE org_id=:org AND id=ANY(:children)
            """), {"org": seed.ORG, "photo": photo_id, "children": [c for c in manifest()[file] if c in scope]})
            if write_media:
                media.save(data, metadata, file_id=photo_id)
        for index, (login, body) in enumerate(post["comments"]):
            comment_id, when = hid("comment", post["key"], index), created + timedelta(minutes=23 * (index + 1))
            connection.execute(text("""
                INSERT INTO feed_comments(id,org_id,post_id,author_id,body,created_at)
                VALUES (:id,:org,:post,:author,:body,:when)
            """), {"id": comment_id, "org": seed.ORG, "post": post_id, "author": USERS[login]["id"], "body": body,
                   "when": when})
            if USERS[login]["id"] != author:
                notify(connection, author, "feed_comment", f"feed_comment:{comment_id}", when, subject=post_id,
                       subject_type="feed_post", read=when + timedelta(hours=1) if post.get("date") or post["days_ago"] > 2 else None)
        fans = readers(post, author)
        for index in range(min(post["likes"], len(fans))):
            connection.execute(text("""
                INSERT INTO feed_likes(org_id,post_id,user_id,created_at) VALUES (:org,:post,:user,:when)
                ON CONFLICT DO NOTHING
            """), {"org": seed.ORG, "post": post_id, "user": fans[(number * 3 + index) % len(fans)],
                   "when": created + timedelta(minutes=11 * (index + 1))})


def readers(post, writer):
    """반 글은 그 반 보호자가, 원 글은 누구나 좋아요를 눌러요. 글마다 다른 사람부터 돌아가며 골라요."""
    classroom = CLASSES[post["class"]][0] if post["class"] else None
    return [user["id"] for user in seed.USERS if user["id"] != writer and (classroom is None or any(
        user["id"] in child["guardian_ids"] and child["classroom_id"] == classroom for child in seed.CHILDREN))]


def seed_replies(connection, convert=lambda value: value):
    """이미 있는 글에도 답글과 댓글 좋아요를 더하기만 해요. 지운 댓글에는 안 달고, 사람이 지운 답글도 다시 살리지 않아요."""
    org = convert(seed.ORG)
    for number, post in enumerate(COMMUNITY["posts"]):
        replies = post.get("replies", [])
        ids = [convert(hid("reply", post["key"], index)) for index in range(len(replies))]
        roots = [convert(hid("comment", post["key"], index)) for index in range(len(post["comments"]))]
        added = 0
        for index, reply in enumerate(replies):
            added += connection.execute(text("""
                INSERT INTO feed_comments(id,org_id,post_id,author_id,body,created_at,parent_id,reply_to_id)
                SELECT :id,c.org_id,c.post_id,u.id,:body,c.created_at+make_interval(mins => :later),c.id,
                    (SELECT id FROM feed_comments WHERE id=:target)
                FROM feed_comments c JOIN users u ON u.id=:author AND u.org_id=c.org_id AND u.is_active
                WHERE c.id=:root AND c.org_id=:org AND c.deleted_at IS NULL ON CONFLICT (id) DO NOTHING
            """), {"id": ids[index], "org": org, "root": roots[reply["on"]], "body": reply["body"], "later": 9 * (index + 1),
                   "author": convert(USERS[reply["author"]]["id"]), "target": ids[reply["to"]] if "to" in reply else None}).rowcount
        if not added:
            continue  # 처음 넣을 때만 좋아요를 눌러요. 사람이 취소한 좋아요는 그대로 둬요.
        liked = [*zip(roots, post["comments"], post["comment_likes"]),
                 *((key, (reply["author"],), reply.get("likes", 0)) for key, reply in zip(ids, replies))]
        for step, (key, (login, *_), count) in enumerate(liked):
            fans = readers(post, USERS[login]["id"])
            for index in range(count):
                connection.execute(text("""
                    INSERT INTO feed_comment_likes(org_id,comment_id,user_id,created_at)
                    SELECT c.org_id,c.id,u.id,c.created_at+make_interval(mins => :later) FROM feed_comments c
                    JOIN users u ON u.id=:user AND u.org_id=c.org_id AND u.is_active
                    WHERE c.id=:id AND c.org_id=:org AND c.deleted_at IS NULL ON CONFLICT DO NOTHING
                """), {"id": key, "org": org, "later": 7 * (index + 1),
                       "user": convert(fans[(number * 3 + step * 5 + index) % len(fans)])})


class Steps:
    """요청 한 건의 이력을 실제 처리와 같은 함수로 남기고, 시각만 지난 때로 옮겨요."""

    def __init__(self, connection, req, start):
        self.connection, self.req, self.when = connection, req, start

    def stamp(self, event, minutes):
        self.when += timedelta(minutes=minutes)
        values = {"id": event["id"], "org": seed.ORG, "when": self.when, "key": f"event:{event['id']}:%"}
        self.connection.execute(text("UPDATE events SET created_at=:when WHERE id=:id"), values)
        self.connection.execute(text(f"""UPDATE notifications SET created_at=:when,deliver_after=:when,{SENT}
            WHERE org_id=:org AND dedupe_key LIKE :key"""), values)

    def note(self, action, minutes=1, **kw):
        self.stamp(record(self.connection, self.req, action, **kw), minutes)

    def move(self, status, action, minutes=1, **kw):
        self.stamp(set_status(self.connection, self.req, status, action=action, **kw), minutes)

    def card(self, key, kind, assignee, draft, **columns):
        row = dict(self.connection.execute(text("""
            INSERT INTO cards(id,org_id,request_id,kind,status,assignee_id,due_at,draft,check_result,created_at,updated_at)
            VALUES (:id,:org,:request,:kind,'pending',:assignee,:due,CAST(:draft AS jsonb),CAST(:check AS jsonb),:when,:when)
            RETURNING *
        """), {"id": hid("card", key, kind), "org": seed.ORG, "request": self.req["id"], "kind": kind,
               "assignee": assignee, "when": self.when, "draft": json.dumps(draft, ensure_ascii=False),
               "due": due_at(self.req["created_at"], self.req["type"], self.req["risk_level"], kind),
               "check": json.dumps(columns.get("check")) if columns.get("check") else None}).mappings().one())
        self.note("created", card=row, actor_type="agent", agent_name="supervisor")
        return row

    def care(self, teacher, result=None, completed=None):
        """담임이 확인하고, result가 있으면 완료까지 해요."""
        snapshot = {k: self.req["care_detail"].get(k) for k in ("pickup_guardian_id", "pickup_name", "pickup_relation")
                    } if self.req["type"] == "pickup" else {}
        self.connection.execute(text("UPDATE requests SET assignee_id=:teacher WHERE id=:id"),
                                {"teacher": teacher, "id": self.req["id"]})
        self.req["assignee_id"] = teacher
        self.move("assigned", "checked", 25, actor_type="user", actor_id=teacher, care_decision="confirm", version=1,
                  pickup_snapshot=snapshot)
        if result:
            self.move("completed", "completed", (completed - self.when).total_seconds() / 60 if completed else 300, actor_type="user", actor_id=teacher, care_decision="complete",
                      version=1, pickup_snapshot={}, result_line=result)

    def close(self):
        """요청·카드의 시각 칸을 이력과 맞춰요."""
        self.connection.execute(text("""
            UPDATE requests SET updated_at=:when, closed_at=CASE WHEN closed_at IS NULL THEN NULL ELSE :when END
            WHERE id=:id"""), {"id": self.req["id"], "when": self.when})
        self.connection.execute(text(f"""UPDATE notifications SET {SENT}
            WHERE org_id=:org AND request_id=:id AND status='pending'"""), {"org": seed.ORG, "id": self.req["id"]})


def seed_requests(connection, on, days, relative, *, requests=None):
    director = seed.DIRECTOR
    if relative:
        # 고정 날짜(11/16~20) 요청을 오늘로 끝나는 등원일 닷새로 옮겨요. 지난 날의 투약·귀가는 처리 끝난 것으로 둬요.
        window = sorted(([on] if school_day(on) else []) + days)[-5:]
        dated = [r for r in seed.DEMO_NOTE_REQUESTS if "created_at" in r]
        slots = dict(zip(sorted({r["created_at"].astimezone(KST).date() for r in dated}), window, strict=True))
        for source in dated:
            old = source["created_at"]
            new = datetime.combine(slots[old.astimezone(KST).date()], old.astimezone(KST).timetz())
            values = {"id": source["id"], "org": seed.ORG, "old": old, "new": new}
            req = connection.execute(text("""UPDATE requests SET created_at=:new,updated_at=:new
                WHERE id=:id AND org_id=:org AND created_at=:old AND status='received' RETURNING *"""),
                values).mappings().one_or_none()
            if req is None:
                continue
            connection.execute(text("""UPDATE request_messages SET created_at=:new
                WHERE request_id=:id AND org_id=:org AND created_at=:old"""), values)
            if req["type"] in CARE_REQUEST_TYPES and new.date() < on:
                steps = Steps(connection, dict(req), new)
                steps.care(seed.TEACHER, "투약 완료 처리했어요" if req["type"] == "medication" else "귀가 요청을 완료 처리했어요")
                steps.close()
    for spec in COMMUNITY["requests"] if requests is None else requests:
        child = CHILDREN[spec["child"]]
        parents = guardians(connection, child["id"])
        if not parents:
            continue
        teacher = next(t for c, t in CLASSES.values() if c == child["classroom_id"])
        day = date.fromisoformat(spec["date"]) if "date" in spec else on if spec["day"] == 0 else days[spec["day"] - 1]
        start = at(day, spec["time"])
        care = dict(spec.get("care", {}))
        if care.pop("pickup_self", False):
            care.update(pickup_guardian_id=str(parents[0]), pickup_relation=seed.GUARDIAN_RELATIONS.get(
                (child["id"], parents[0]), "other"), pickup_name=next(
                u["display_name"] for u in seed.USERS if u["id"] == parents[0]))
        risk = {"urgent": "urgent", "uncertain": "uncertain"}.get(spec["state"])
        row = connection.execute(text("""
            INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,
                care_detail,created_at,updated_at)
            VALUES (:id,:org,:class,:child,:parent,:key,:type,:title,:body,CAST(:care AS jsonb),:start,:start)
            ON CONFLICT DO NOTHING RETURNING *
        """), {"id": hid("request", spec["key"]), "org": seed.ORG, "class": child["classroom_id"], "child": child["id"],
               "parent": parents[0], "key": f"history:{spec['key']}", "type": spec["type"],
               "title": spec.get("title", spec["body"]), "body": spec["body"], "start": start,
               "care": json.dumps(care, ensure_ascii=False)}).mappings().one_or_none()
        if row is None:
            continue
        steps = Steps(connection, dict(row), start)
        connection.execute(text("""INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body,created_at)
            VALUES (:org,:id,'user',:parent,:body,:start)"""), {**row, "org": seed.ORG, "parent": parents[0], "start": start})
        steps.note("created", 0, to_status="received", actor_type="user", actor_id=parents[0])
        if spec["type"] in CARE_REQUEST_TYPES:
            if spec["state"] != "care_new":
                steps.care(teacher, spec.get("result"), at(day, spec["result_time"]) if spec.get("result_time") else None)
            steps.close()
            continue
        steps.req.update(connection.execute(text("""
            UPDATE requests SET topic_key=:topic,urgency='normal',risk_level=:risk,risk_category=:category,
                intent='ask',assignee_id=:teacher WHERE id=:id RETURNING *
        """), {"id": row["id"], "topic": spec["topic"], "risk": risk or "normal", "teacher": teacher,
               "category": spec.get("risk_category")}).mappings().one())
        steps.move("classified", "classified", actor_type="agent", agent_name="supervisor")
        steps.move("assigned", "assigned", 0, actor_type="agent", agent_name="supervisor")
        reason = {"risk_reason": spec["reason"]} if spec.get("reason") else {}
        # 긴급은 초안 없이 사람이 직접 써요. 그 밖에는 확인을 기다리는 초안을 둬요.
        reply = steps.card(spec["key"], "reply_draft", teacher, {"summary": spec["body"][:60], "no_evidence": True,
            "text": spec.get("draft", ""), **reason}, check={"passed": True, "issues": [], "attempt": 1}
            if spec.get("draft") else None)
        if spec.get("remember"):
            from app.modules.documents.parsing import parse_document

            parsed = parse_document((seed.fixtures_dir() / spec["evidence"][0]).read_text())
            chunk = connection.scalar(text("""SELECT c.id FROM document_chunks c JOIN documents d
                ON (d.id,d.org_id)=(c.document_id,c.org_id) WHERE d.org_id=:org AND d.content_sha256=:sha
                AND d.status='active' AND position(:quote in c.content)>0 ORDER BY c.id LIMIT 1"""),
                {"org": seed.ORG, "sha": parsed.content_sha256, "quote": spec["quote"]})
            if chunk:
                connection.execute(text("INSERT INTO card_evidence(org_id,card_id,chunk_id,rank,quote) "
                    "VALUES (:org,:card,:chunk,1,:quote)"),
                    {"org": seed.ORG, "card": reply["id"], "chunk": chunk, "quote": spec["quote"]})
                connection.execute(text("UPDATE cards SET draft=draft || CAST(:evidence AS jsonb) WHERE id=:id"),
                                   {"id": reply["id"], "evidence": json.dumps({"no_evidence": False})})
        steps.note("drafted", card=reply, actor_type="agent", agent_name="document")
        if risk:
            report = steps.card(spec["key"], "director_report", director, {"summary": spec["body"][:60], **reason})
            steps.move("escalated", "escalated", card=report, actor_type="agent", agent_name="supervisor", reason="risk")
            steps.close()
            continue
        steps.move("awaiting_review", "checked", card=reply, actor_type="agent", agent_name="checker")
        if spec["state"] == "on_hold":
            reply.update(status="on_hold", hold_until=on + timedelta(days=2))
            connection.execute(text("UPDATE cards SET status='on_hold',hold_until=:hold_until WHERE id=:id"), reply)
            steps.move("on_hold", "held", 40, card=reply, actor_type="user", actor_id=teacher)
        elif spec["state"] == "done":
            steps.when += timedelta(minutes=35)
            connection.execute(text("""INSERT INTO approvals(card_id,org_id,card_version,decided_by,decision,created_at)
                VALUES (:id,:org,1,:teacher,'approve',:when)"""),
                {"id": reply["id"], "org": seed.ORG, "teacher": teacher, "when": steps.when})
            connection.execute(text("""UPDATE cards SET status='done',version=2,updated_at=:when,closed_at=:when
                WHERE id=:id"""), {"id": reply["id"], "when": steps.when})
            connection.execute(text("""INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body,created_at)
                VALUES (:org,:id,'user',:teacher,:body,:when)"""),
                {"org": seed.ORG, "id": row["id"], "teacher": teacher, "body": spec["draft"], "when": steps.when})
            reply["status"] = "done"
            steps.move("approved", "approved", 0, card=reply, actor_type="user", actor_id=teacher)
            steps.move("sent_or_booked", "sent", 0, card=reply, actor_type="user", actor_id=teacher)
            steps.move("completed", "completed", 0, card=reply, actor_type="user", actor_id=teacher)
        steps.close()


def seed_consultations(connection, on, now, *, future=True, consultations=None):
    from db.seeds.consultations import seed_case

    ahead, back = school_days(on, 8, 1), school_days(on, 8)
    for spec in COMMUNITY["consultations"] if consultations is None else consultations:
        if not future and spec.get("day", 0) > 0:
            continue  # 촬영용 원은 지난 상담만 두고 앞으로 예약할 시간은 비워요.
        child, teacher = CHILDREN[spec["child"]], USERS[spec["teacher"]]["id"]
        parents = guardians(connection, child["id"])
        if not parents:
            continue
        day = date.fromisoformat(spec["date"]) if "date" in spec else (
            back[-spec["day"] - 1] if spec["day"] < 0 else ahead[spec["day"] - 1])
        start = at(day, spec["time"])
        booking = seed_case(connection, spec["key"], start, child["classroom_id"], child["id"], parents[0], teacher,
                            done=start < now, body=spec["body"], video="transcript" in spec,
                            created=datetime.combine(min(day, on) - timedelta(days=3), time(9, 10), KST))
        if booking and spec.get("note") and start < now:
            # 음성은 확정 때 지우므로 확정된 기록에는 파일이 없어요. 가상 음성을 지어내지 않아요.
            content = dict(spec["note"])
            after = content.pop("follow_up_days")
            content["follow_up_date"] = (day + timedelta(days=after)).isoformat() if after else None
            noted = start + timedelta(hours=1)
            connection.execute(text("""
                INSERT INTO consultation_notes(id,org_id,booking_id,created_by,status,ai_original,content,
                    created_at,updated_at,confirmed_at,confirmed_by)
                VALUES (:id,:org,:booking,:teacher,'confirmed',CAST(:original AS jsonb),CAST(:content AS jsonb),
                    :noted,:noted,:noted,:teacher) ON CONFLICT DO NOTHING
            """), {"id": hid("consult-note", spec["key"]), "org": seed.ORG, "booking": booking, "teacher": teacher,
                   "noted": noted, "content": json.dumps(content, ensure_ascii=False),
                   "original": json.dumps({"transcript": spec.get("transcript", "(가상 상담 기록이라 받아쓴 글은 없어요.)"),
                                           "content": content},
                                          ensure_ascii=False)})


def event_day(on):
    """원 일정표에서 on 뒤 가장 가까운 행사 날짜를 찾아요. 일정과 겹치는 모임을 만들 때 써요."""
    import re

    found = []
    for path in sorted((seed.fixtures_dir() / "schedule").glob("SC-20??-??.md")):
        year = int(path.stem[3:7])
        for month, day in re.findall(r"^\|\s*\**(\d\d)-(\d\d)\(", path.read_text(), flags=re.M):
            found.append(date(year, int(month), int(day)))
    return min((day for day in found if day > on), default=None)


def seed_meetups(connection, on, now):
    saturday = on + timedelta(days=(5 - on.weekday()) % 7 or 7)  # 다음 토요일. weekend -1은 지지난 토요일이에요.
    for spec in COMMUNITY["meetups"]:
        classroom = CLASSES[spec["class"]][0]
        meetup_id, organizer = hid("meetup", spec["key"]), USERS[spec["organizer"]]["id"]
        slots = []
        for index, slot in enumerate(spec["slots"]):
            day = event_day(on) if slot.get("event_day") else saturday + timedelta(weeks=slot["weekend"] - 1)
            if day is None:
                break
            start = at(day, slot["start"])
            slots.append({"id": hid("meetup-slot", spec["key"], index), "org": seed.ORG, "meetup": meetup_id,
                          "start": start, "end": start + timedelta(minutes=slot["minutes"])})
        created = now - timedelta(days=spec["created_days_ago"], hours=3)
        if not slots or not connection.scalar(text("""
            INSERT INTO class_meetups(id,org_id,classroom_id,organizer_id,title,place,created_at)
            SELECT :id,:org,:class,:organizer,:title,:place,:created
            WHERE EXISTS (SELECT 1 FROM users WHERE id=:organizer AND org_id=:org AND is_active)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"id": meetup_id, "org": seed.ORG, "class": classroom, "organizer": organizer,
               "title": spec["title"], "place": spec["place"], "created": created}):
            continue
        connection.execute(text("""INSERT INTO class_meetup_slots(id,org_id,meetup_id,start_at,end_at)
            VALUES (:id,:org,:meetup,:start,:end)"""), slots)
        log(connection, organizer, "class_meetup_created", created, meetup_id=str(meetup_id))
        for answer in ("yes", "no"):
            for index, login in enumerate(spec[answer]):
                connection.execute(text("""
                    INSERT INTO class_meetup_rsvps(org_id,meetup_id,guardian_id,attendance,updated_at)
                    VALUES (:org,:meetup,:user,:answer,:when) ON CONFLICT DO NOTHING
                """), {"org": seed.ORG, "meetup": meetup_id, "user": USERS[login]["id"], "answer": answer,
                       "when": created + timedelta(hours=index + 1)})
        if spec["status"] == "fixed":
            fixed = created + timedelta(days=1)
            connection.execute(text("UPDATE class_meetups SET status='fixed',fixed_slot_id=:slot WHERE id=:id"),
                               {"slot": slots[0]["id"], "id": meetup_id})
            log(connection, organizer, "class_meetup_fixed", fixed, meetup_id=str(meetup_id))
            for child in seed.CHILDREN:
                for parent in child["guardian_ids"] if child["classroom_id"] == classroom else []:
                    notify(connection, parent, "class_meetup_fixed", f"history:meetup:{spec['key']}:{parent}", fixed,
                           body=spec["title"] + " · " + notification_title("class_meetup_fixed"),
                           read=fixed + timedelta(hours=2))


def seed_bus(connection, days):
    """지난 등원일 닷새의 등원·하원 운행 기록. 위치는 운행이 끝나면 지우므로 넣지 않아요."""
    if not connection.scalar(text("SELECT EXISTS (SELECT 1 FROM bus_routes WHERE id=:id AND org_id=:org)"),
                             {"id": seed.BUS_ROUTE, "org": seed.ORG}):
        return
    for day in days[:5]:
        for direction, clock in (("inbound", "08:20"), ("outbound", "16:50")):
            run_id, start = hid("bus-run", day, direction), at(day, clock)
            stops = seed.BUS_STOPS if direction == "inbound" else seed.BUS_STOPS[::-1]
            arrivals = {str(stop["id"]): (start + timedelta(minutes=5 * (index + 1))).isoformat()
                        for index, stop in enumerate(stops)}
            end = start + timedelta(minutes=5 * len(stops))
            if not connection.scalar(text("""
                INSERT INTO bus_runs(id,org_id,route_id,direction,status,started_at,ended_at,teacher_id,stop_arrivals)
                VALUES (:id,:org,:route,:direction,'ended',:start,:end,:teacher,CAST(:arrivals AS jsonb))
                ON CONFLICT DO NOTHING RETURNING id
            """), {"id": run_id, "org": seed.ORG, "route": seed.BUS_ROUTE, "direction": direction, "start": start,
                   "end": end, "teacher": seed.TEACHER_AIDE, "arrivals": json.dumps(arrivals)}):
                continue
            log(connection, None, "completed", end, run_id=str(run_id), reason="last_stop")
            for (child, way), stop in seed.BUS_ASSIGNMENTS.items():
                if way != direction or not connection.scalar(text(
                        "SELECT EXISTS (SELECT 1 FROM bus_stop_children WHERE child_id=:child AND stop_id=:stop)"),
                        {"child": child, "stop": stop}):
                    continue
                connection.execute(text("""INSERT INTO bus_run_alerts(org_id,run_id,child_id)
                    VALUES (:org,:run,:child) ON CONFLICT DO NOTHING"""), {"org": seed.ORG, "run": run_id, "child": child})
                due = datetime.fromisoformat(arrivals[str(stop)]) - timedelta(minutes=5)
                for parent in guardians(connection, child):
                    notify(connection, parent, "bus_arriving", f"bus:{run_id}:{child}:{parent}", due,
                           read=due + timedelta(minutes=10))


def seed_history(connection, *, on=None, write_media=True, relative_requests=False, future_consultations=True):
    """relative_requests: 고정 날짜 보호자 요청도 오늘 기준으로 옮겨요(QA 원 전용. 데모 원은 기존 날짜를 지켜요)."""
    now = datetime.now(KST)
    now = datetime.combine(on, now.timetz()) if on else now  # 기준일을 주면 '지금'도 그날로 봐요.
    on = now.date()
    from db.seeds.fill import seed_guardians
    from db.seeds.care_notes import seed_care_notes
    seed_guardians(connection)
    seed_care_notes(connection)
    days = school_days(on, len(NOTES))
    seed_class_photos(connection, days, write_media)
    seed_notes(connection, days)
    seed_feed(connection, now, write_media)
    seed_replies(connection)
    seed_requests(connection, on, days, relative_requests)
    seed_consultations(connection, on, now, future=future_consultations)
    seed_meetups(connection, on, now)
    seed_bus(connection, days)


if __name__ == "__main__":
    from app.core.db import transaction

    with transaction() as connection:
        seed_history(connection)
    print("지난 2주 가상 자료 시드 완료 (이미 있는 행은 유지)")
