"""[TEST] 전용으로 새로 만든 빈 시험 DB에서 실행해요."""

import json
import os
from pathlib import Path
from sqlalchemy import text
from app.core import db
from app.mock import seed
import re
import pytest
from app.core import users, scope
from app.core.errors import ApiError
from app.modules.daily_notes import notes
from app.api.schemas.actions import NotePatchIn


@pytest.fixture
def empty_database(db_engine):
    url = db.database_url()
    if (
        os.environ.get("TEST_DATABASE_URL") != os.environ["DATABASE_URL"]
        or not re.fullmatch(r"t_[0-9a-f]{12}", url.database or "")
        or url.port != 55433
        or url.host != "127.0.0.1"
        or os.getenv("DATA_BACKEND") != "db"
    ):
        raise RuntimeError("공용 시험 래퍼가 만든 DB가 필요해요")
    with db_engine.connect() as c:
        assert c.scalar(text("SELECT current_database()")) == url.database
        assert not c.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))


def save(rows, summary):
    Path(os.environ["NOTE_BASELINE_OUT"]).write_text(
        json.dumps(dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2) + "\n"
    )
    print("[TEST]", summary)


def test_two_classes(empty_database, request):
    engine = request.getfixturevalue("seeded_db")
    user = users.get_user(seed.TEACHER)
    assert user.role == "teacher"
    params = dict(org=seed.ORG, room=seed.CLASS_STAR, other=seed.CLASS_SUN, teacher=user.id)
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO classroom_staff(org_id,classroom_id,user_id)
                          VALUES (:org,:other,:teacher)"""),
            params,
        )
        assert all(scope._classroom(c, user, room) for room in (seed.CLASS_STAR, seed.CLASS_SUN))
        batch = c.scalar(
            text("""INSERT INTO daily_note_inputs(org_id,classroom_id,author_id,note_date)
                         VALUES (:org,:room,:teacher,current_date) RETURNING id"""),
            params,
        )
        children = c.scalars(
            text("""SELECT id FROM children WHERE classroom_id=:room AND org_id=:org
                                      ORDER BY id LIMIT 10"""),
            params,
        ).all()
        assert len(set(children)) == 10
        ids = [
            c.scalar(
                text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date)
                VALUES (:org,:batch,:child,current_date) RETURNING id"""),
                dict(params, batch=batch, child=k),
            )
            for k in children
        ]
        docs = {}
        for k, (room, visibility) in enumerate(
            (
                (seed.CLASS_STAR, "parents"),
                (seed.CLASS_SUN, "staff"),
                (seed.CLASS_SUN, "parents"),
                (seed.CLASS_SUN, "all"),
            ),
            1,
        ):
            doc = c.scalar(
                text("""INSERT INTO documents (org_id,title,doc_type,source,status,ingest_status,
                           content_sha256,is_virtual,visibility) VALUES (:org,:title,'consult_timetable','virtual',
                           'active','succeeded',:hash,true,:visibility) RETURNING id"""),
                dict(params, title=f"[TEST] {k}", hash=f"{k:064x}", visibility=visibility),
            )
            c.execute(
                text("""INSERT INTO document_classrooms(org_id,document_id,classroom_id)
                              VALUES (:org,:doc,:room)"""),
                dict(params, doc=doc, room=room),
            )
            docs[k] = doc

    def read(note):
        with engine.connect() as c:
            return c.execute(
                text("SELECT version,content FROM daily_notes WHERE id=:id"), dict(id=note)
            ).one()

    rows = []
    for i, note in enumerate(ids, 1):
        for group, k in (("same", 1), ("staff", 2), ("other", 3 if i <= 5 else 4)):
            before = read(note)
            body = NotePatchIn(
                content={
                    "items": [
                        dict(
                            key="day",
                            label="오늘",
                            value=f"[TEST] 자료 {k}",
                            source=dict(type="document", document_id=docs[k], document_title=f"[TEST] {k}"),
                        )
                    ]
                },
                version=before.version,
            )
            try:
                notes.patch(user, note, body)
                status = "accepted"
            except ApiError as e:
                status = str(e.status)
            after = read(note)
            saved = after.content["items"][0]["source"]["document_id"] == str(docs[k])
            assert (
                (saved and after.version == before.version + 1)
                if status == "accepted"
                else (not saved and after == before)
            )
            rows.append(
                dict(
                    case=i,
                    group=group,
                    visibility={1: "parents", 2: "staff", 3: "parents", 4: "all"}[k],
                    status=status,
                    saved=saved,
                    version_before=before.version,
                    version_after=after.version,
                )
            )
    assert len(rows) == 30
    assert all(r["saved"] == (r["group"] != "staff") for r in rows)
    assert all(r["status"] == "422" for r in rows if r["group"] == "staff")
    save(rows, {g: sum(r["saved"] for r in rows if r["group"] == g) for g in ("same", "staff", "other")})
