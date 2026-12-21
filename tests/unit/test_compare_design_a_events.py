"""설계 A의 설치 경계와 사건을 독립 복원 DB에서 검증해요."""

import ast
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, text

from agents.compare.design_a import events
from app.core.pii_fields import pii_json
from app.mock import seed
from tools.eval_compare import env

PACKAGE = Path(events.__file__).parent
SEED = env.DEFAULT_FOLDER.with_name("2026-12-16-150")
IDENTITY = {"organizations", "classrooms", "users", "classroom_staff", "children", "child_guardians", "user_consents"}
SAME = """face_gallery growth_videos daily_records daily_notes daily_note_inputs rooms saved_answers saved_answer_sources
          documents document_chunks document_classrooms memories memory_rules cards card_evidence approvals""".split()
COPIES = dict({name: name for name in SAME}, photos="class_photos", photo_faces="class_photo_faces",
              staff_busy="staff_busy_blocks", consult_slots="consultation_slots", consult_bookings="consultation_bookings",
              consult_notes="consultation_notes", meetups="class_meetups", meetup_slots="class_meetup_slots",
              meetup_rsvps="class_meetup_rsvps")
SPLITS = [
    ("care_requests", "care_messages", "('medication','pickup')"),
    ("consult_requests", "consult_messages", "('consultation')"),
    ("inquiries", "inquiry_messages", "('inquiry','complaint')"),
]
WORK = {"photo_jobs", "note_runs", "event_checks", "reply_tasks", "holds", "dispatch"}


@pytest.fixture
def engine():
    if not shutil.which("docker") or not env.template_ready(SEED):
        pytest.skip("비교용 150건 시드가 필요해요")
    with env.restore(SEED) as db:
        events.install(db)
        yield db


def test_install_preserves_rows_keys_and_chunk_hashes(engine):
    inspector = inspect(engine)
    with engine.connect() as conn:
        def compare(target, source, where=""):
            keys = inspector.get_pk_constraint(source, schema="public")["constrained_columns"]
            assert keys and inspector.get_pk_constraint(target, schema="design_a")["constrained_columns"] == keys
            columns = ",".join(keys)
            if source == "document_chunks":
                columns += ",sha256(convert_to(content,'UTF8')),sha256(vector_send(embedding))"
            actual = conn.execute(text(f"SELECT {columns} FROM design_a.{target} ORDER BY {','.join(keys)}")).all()
            expected = conn.execute(text(f"SELECT {columns} FROM public.{source} {where} ORDER BY {','.join(keys)}")).all()
            assert actual == expected, target

        for target, source in COPIES.items():
            compare(target, source)
        for requests, messages, types in SPLITS:
            compare(requests, "requests", f"WHERE type IN {types}")
            compare(messages, "request_messages", f"WHERE request_id IN (SELECT id FROM public.requests WHERE type IN {types})")
        for table in WORK:
            assert conn.scalar(text(f"SELECT count(*) FROM design_a.{table}")) == 0
        assert set(inspector.get_table_names(schema="design_a")) == (
            WORK | set(COPIES) | {table for req, msg, _ in SPLITS for table in (req, msg)})


def test_event_card_key_matches_grouping_even_with_nulls(engine):
    with engine.begin() as conn:
        def add(event="e", version=1, **draft):
            return conn.scalar(text("""
                INSERT INTO design_a.cards (event_id,version,org_id,kind,draft)
                VALUES (:event,:version,:org,'reply_draft',CAST(:draft AS jsonb))
                ON CONFLICT DO NOTHING RETURNING status
            """), dict(event=event, version=version, org=seed.ORG, draft=json.dumps(draft)))

        assert add() == "pending"
        assert add(text="다른 문안") is None
        assert add(purpose=7) is None
        assert add(purpose="correction") == "pending"
        assert add(purpose="correction") is None
        assert add(version=2) == "pending"
        assert add(event=None) == add(event=None) == "pending"


def test_runtime_sql_and_imports_are_isolated():
    # 설치 SQL에만 원본 복사 허용. 서비스 SQL의 무스키마 표도 거절해요.
    sources = {"public." + name for name in set(COPIES.values()) | {"requests", "request_messages", "events"}}
    shared = {"public." + name for name in IDENTITY}

    def check_sql(path, sql):
        sql = sql.lower()
        for op, table in re.findall(r'\b(from|join|update|into|truncate|table|references)\s+([\w."]+)', sql):
            if path.name == "schema.sql" and op == "from" and table in sources:
                assert re.search(r"\binsert into design_a\.", sql)
            elif table in shared:
                assert op in {"from", "join"}, (path, table)
                if "delete" in sql:
                    assert table == "public.user_consents" and path.name == "events.py"
            else:
                assert table.startswith("design_a."), (path, table)

    for path in PACKAGE.rglob("*.sql"):
        for statement in path.read_text().split(";"):
            check_sql(path, statement)
            for name in re.findall(r"\(LIKE\s+([\w.]+)", statement, re.I):
                assert path.name == "schema.sql" and name in sources
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                prefix = ""
                if isinstance(node, ast.ImportFrom):
                    assert node.level <= 1, path
                    prefix = node.module or ""
                for alias in node.names:
                    name = f"{prefix}.{alias.name}".lstrip(".")
                    if name.startswith("agents.compare."):
                        assert name.startswith("agents.compare.design_a.") or name in {
                            "agents.compare.holds", "agents.compare.worker.Trace",
                            "agents.compare.worker.Measured", "agents.compare.worker.encode",
                        }
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                check_sql(path, node.value)


def test_notice_shift_and_confirmation_preserve_public(engine):
    scope = SimpleNamespace(fixtures=env)
    shifted = events.apply_action(engine, "notice_shift", scope, [])
    notice = shifted["notice"]
    assert set(shifted) == {"notice"} and notice["document"] == "NT-2026-36" and notice["date"] == "2026-12-11"
    def changed(conn):
        rows = conn.execute(pii_json("""SELECT a.id,a.content AS actual,p.content AS original
            FROM design_a.document_chunks a JOIN public.document_chunks p USING (id)""",
            reads=("actual=document_chunks.content", "original=document_chunks.content"))).all()
        return [r for r in rows if r.actual != r.original]
    with engine.connect() as conn:
        rows = changed(conn)
        assert rows and {r[0] for r in rows} <= set(notice["chunks"])
        assert any("12/11(금)" in a and "12/10(목)" in p for _, a, p in rows)
    confirmed = events.apply_action(engine, "director_confirm", scope, [])
    assert confirmed == {"human": "director_confirm", "notice": dict(notice, date="2026-12-10")}
    with engine.connect() as conn:
        assert not changed(conn)


def test_recital_confirmation_weekday_and_pending_correction(engine):
    def read_chunk(schema):
        with engine.connect() as conn:
            return conn.scalar(pii_json(f"SELECT content FROM {schema}.document_chunks WHERE id=30", reads=("document_chunks.content",)))

    original = read_chunk("public")
    shifted = events.apply_action(engine, "recital_shift", None, [])
    assert shifted == {"notice": {"document": "NT-2026-34", "chunks": [30],
                                  "before": "재롱잔치는 12/18(금)", "after": "재롱잔치는 12/17(목)"}}
    assert read_chunk("design_a") == original.replace("재롱잔치는 12/18(금)", "재롱잔치는 12/17(목)")
    assert events.apply_action(engine, "recital_confirm", None, [])["human"] == "recital_confirm"
    assert read_chunk("design_a") == original
    events.apply_action(engine, "weekday_error", None, [])
    wrong_day = original.replace("크리스마스 행사는 12/23(수)", "크리스마스 행사는 12/23(목)")
    assert read_chunk("design_a") == wrong_day
    assert events.apply_action(engine, "pending_correction", None, []) == shifted
    assert read_chunk("design_a") == wrong_day.replace("재롱잔치는 12/18(금)", "재롱잔치는 12/17(목)")
    assert read_chunk("public") == original
    with engine.connect() as conn:
        status, actual, original = conn.execute(pii_json("""
            SELECT a.status,a.draft AS actual,p.draft AS original FROM design_a.cards a
            JOIN public.cards p USING (id) WHERE a.id='bd3521c2-dd34-53b4-8210-3ccc9fe11524'
        """, reads=("actual=cards.draft", "original=cards.draft"))).one()
        assert (status, actual.get("purpose"), original.get("purpose")) == ("pending", "correction", None)


def test_face_withdrawn_only_removes_target_consent(engine):
    def consents():
        with engine.connect() as conn:
            return set(conn.execute(text("SELECT id,org_id,user_id,item FROM public.user_consents")))

    before = consents()
    assert events.apply_action(engine, "face_withdrawn", None, []) == {"action": "face_withdrawn"}
    after = consents()
    assert after < before
    assert [tuple(row[1:]) for row in before - after] == [(seed.ORG, seed.demo_id("4503"), "child_face")]


def test_teacher_selects_first_future_slot_for_same_child_and_class():
    scope = SimpleNamespace(child_id="c", classroom_id="room", now=env.START)

    def card(child, room, *hours):
        return dict(child_id=child, classroom_id=room, kind="consult_slots",
                    draft={"slots": [{"start": env.START.replace(hour=h).isoformat()} for h in hours]})

    history = [{}, {"cards": [card("c", "other", 15), card("other", "room", 15), card("c", "room", 13, 14)]}]
    assert events.apply_action(None, "teacher_confirm", scope, history) == {"human": "teacher_confirm", "selected": None}
    history.append({"cards": [card("c", "room", 17, 16)]})
    assert events.apply_action(None, "teacher_confirm", scope, history) == {
        "human": "teacher_confirm", "selected": {"start": env.START.replace(hour=17).isoformat()}}
    assert events.apply_action(None, None, scope, history) == {}
    with pytest.raises(ValueError):
        events.apply_action(None, "unknown", scope, history)
