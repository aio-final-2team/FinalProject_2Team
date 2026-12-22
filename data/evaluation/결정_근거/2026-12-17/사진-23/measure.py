"""[TEST] 전용으로 새로 만든 빈 시험 DB에서 실행해요."""
import json
import os
from pathlib import Path
from sqlalchemy import text
from app.core import db
from app.mock import seed
from tests import conftest


def fresh():
    url = db.database_url()
    if (os.environ.get("TEST_DATABASE_URL") != os.environ["DATABASE_URL"]
            or not url.database.endswith("_test") or (url.port or int(url.query.get("port", 5432))) == 5432
            or url.host not in (None, "localhost", "127.0.0.1")):
        raise RuntimeError("격리 시험 DB가 필요해요")
    engine = db.get_engine()
    with engine.connect() as conn:
        if conn.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")):
            raise RuntimeError("비어 있는 DB가 필요해요")
    return conftest.seeded_db.__wrapped__(engine, conftest.alembic_config.__wrapped__(engine))


def save(rows, summary):
    Path(__file__).with_name("results.json").write_text(json.dumps(
        dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", summary)


from datetime import date
from uuid import uuid4
from unittest.mock import patch
from app.core import users, note_activities as na, config
from app.core.errors import ApiError
from app.modules.photos import class_photos, ports, review
from app.modules.daily_notes import notes
from tests.integration.db.test_class_photos import revoke

assert config.settings.agent_design == "a"
engine = fresh()
day = date(2026,12,17)
teacher, parent = map(users.get_user, (seed.TEACHER,seed.PARENT))
room, org = seed.CLASS_STAR, seed.ORG
rows = []


def batch():
    ids = [uuid4() for _ in range(10)]
    with engine.begin() as c:
        for pid in ids:
            photo = c.execute(text("""
                INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
                VALUES (:id,:org,:room,:teacher,:day,:path,'image/jpeg',10,repeat('a',64),'processing') RETURNING *
            """), dict(id=pid,org=org,room=room,teacher=teacher.id,day=day,path=f"[TEST]/{pid}.jpg")).mappings().one()
            review.enqueue(c, photo, teacher.id)
    return ids


def analyze(ids):
    for pid in ids:
        with engine.begin() as c:
            ports.save_analysis(c, org, pid, 200, [dict(id=uuid4(), org_id=org, photo_id=pid, box=[1,2,3,4],
                det=1.,decision="auto",child_id=seed.CHILD,embedding=bytes(2048),candidates=[])])


def move(target):
    with engine.begin() as c:
        assert c.execute(text("UPDATE children SET classroom_id=:room WHERE id=:id"),
                         dict(room=target,id=seed.CHILD)).rowcount == 1


def observe(group, ids):
    listed = {p["id"] for p in class_photos.parent_list(parent)["items"]}
    with engine.connect() as c:
        covers = {p["id"] for p in ports.cover_photos(c,org,ids,processing=False)}
    for i,pid in enumerate(ids):
        with patch.object(na,"suggest",side_effect=StopIteration):
            try:
                notes.suggest_activities(teacher, room, na.ActivitySuggestIn(note_date=day,photo_ids=[pid]))
            except StopIteration:
                offered = True
            except ApiError as e:
                assert e.code=="VALIDATION_FAILED"
                offered = False
        rows.append(dict(group=group,index=i+1,listed=pid in listed,cover=pid in covers,activity=offered))


moved, after, before = batch(), batch(), batch()
analyze(moved+after)
class_photos.publish(teacher,room,day,moved+after)
observe("control",moved+after)
move(seed.CLASS_SUN)
observe("moved",moved)
move(room)
revoke("child_face")
observe("after",after)
for pid in before:
    try:
        analyze([pid])
    except ApiError as e:
        assert e.code=="CONSENT_REQUIRED"
    else:
        raise AssertionError("unexpected save")
observe("before",before)
summary = {g:{k:sum(r[k] for r in rows if r["group"]==g) for k in ("listed","cover","activity")}
           for g in ("control","moved","after","before")}
assert all(x==20 for x in summary["control"].values()),summary
save(rows,summary)
