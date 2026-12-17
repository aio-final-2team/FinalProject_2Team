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


from uuid import uuid4
from app.modules.daily_notes import review as notes
from app.modules.daily_notes.care_service import close_inputs
from app.modules.photos import review as photos
from app.modules.cards.commands import reviews


def photo(conn, n):
    row = conn.execute(text("""
        INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
        VALUES (:id,:org,:room,:teacher,current_date,'[TEST].jpg','image/jpeg',10,repeat('a',64),'ready') RETURNING *
    """), dict(id=uuid4(), org=seed.ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER)).mappings().one()
    conn.execute(text("""INSERT INTO class_photo_faces(org_id,photo_id,box,det,decision,child_id)
        VALUES (:org,:id,'[1,2,3,4]',1,'auto',:child)"""), dict(org=seed.ORG, id=row["id"], child=seed.CHILD))
    assert conn.execute(text("DELETE FROM user_consents WHERE item='child_face' AND user_id=:u"),
                        dict(u=seed.PARENT)).rowcount
    photos.enqueue(conn, row, seed.TEACHER)
    photos.finish(conn, row, seed.TEACHER)
    state = conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), dict(id=row["id"]))
    return row["id"], {"photo_state": state}, state != "ready"


def close(conn, n):
    blank = ["", " ", "\n", "\t", "  \n "][n % 5]
    entry = conn.execute(text("""
        INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,draft_status,activities)
        VALUES (:org,:room,current_date,:teacher,'running',:activity) RETURNING *
    """), dict(org=seed.ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER, activity=blank)).mappings().one()
    payload = dict(activities=blank, children=[dict(memo=blank, requests=[]) for _ in range(n // 5 + 1)])
    inputs = close_inputs(payload)
    assert not any(inputs)
    applied = []
    msg = notes.NoteReview(conn, entry, lambda: applied.append(1), None).finish(1, inputs)
    count = conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:id"), dict(id=entry["id"]))
    return entry["id"], dict(inputs=inputs, children=len(payload["children"]), blank=blank,
                             returned=msg, writes=count, apply_calls=len(applied)), bool(count or applied)


engine = fresh()
rows, summary = [], {}
for code, run in [("H4", photo), ("H5", close)]:
    group = []
    for n in range(20):
        with engine.connect() as conn:  # 사례마다 저장 결과를 읽은 뒤 되돌려요.
            key, detail, wrong = run(conn, n)
            d = conn.execute(text("SELECT id,status FROM agent_dispatch WHERE incident_id=:key AND seq IS NOT NULL"),
                             dict(key=key)).one()
            codes = list(conn.scalars(text("SELECT code FROM agent_holds WHERE dispatch_id=:d AND released_at IS NULL"),
                                      dict(d=d.id)))
            cards = reviews(conn, seed.ORG, d.id)
            kinds = sorted(c["kind"] for c in cards)
            info = [c["payload"] for c in cards if c["kind"] == "needs_info"]
            check = bool(len(info) == 1 and info[0].get("text") and (
                info[0].get("evidence_ids") == [str(key)] if code == "H4"
                else info[0]["text"] == detail["returned"] and "적어 주세요" in detail["returned"]))
            group.append(dict(code=code, case=n+1, detail=detail, status=d.status, holds=codes, kinds=kinds,
                              notice=[i.get("text") for i in info], info_ok=check, held=codes == [code],
                              report="director_report" in kinds, wrong=wrong or bool(set(kinds)-{"needs_info","director_report"})))
    rows.extend(group)
    summary[code] = {k: sum(r[k] for r in group) for k in ("held","info_ok","report","wrong")}
save(rows, summary)
