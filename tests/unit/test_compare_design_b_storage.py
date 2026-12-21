"""설계 B의 설치·격리·사건 변화를 동결 시드의 일회용 복제본에서 확인해요."""

import ast
import re
from pathlib import Path
from shutil import which
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, text

from agents.compare.design_b import storage
from app.core.pii_fields import pii_json
from app.mock import seed
from tools.eval_compare import env

PACKAGE = Path(storage.__file__).parent
FOLDER = env.DEFAULT_FOLDER.with_name("2026-12-16-150")
IDENTITY = {"organizations", "classrooms", "users", "classroom_staff", "children", "child_guardians", "user_consents"}
COPIES = {
    **{name: name for name in (
        "face_gallery", "growth_videos", "daily_records", "daily_notes", "daily_note_inputs",
        "saved_answers", "saved_answer_sources", "rooms", "documents", "document_chunks", "document_classrooms",
        "memories", "memory_rules", "cards", "card_evidence", "approvals",
    )},
    "care_events": "events",
    "photos": "class_photos", "photo_faces": "class_photo_faces", "staff_busy": "staff_busy_blocks",
    "consult_slots": "consultation_slots", "consult_bookings": "consultation_bookings", "consult_notes": "consultation_notes",
    "meetups": "class_meetups", "meetup_slots": "class_meetup_slots", "meetup_rsvps": "class_meetup_rsvps",
    "care_items": "requests", "threads": "requests", "care_messages": "request_messages", "thread_messages": "request_messages",
}


@pytest.fixture
def engine():
    if not which("docker") or not env.template_ready(FOLDER):
        pytest.skip("비교용 PG 150 시드가 필요해요")
    with env.restore(FOLDER) as db:
        storage.install(db)
        yield db


def test_seed_keys_partitions_and_vectors(engine):
    with engine.connect() as conn:
        meta = inspect(conn)
        for target, source in COPIES.items():
            keys = meta.get_pk_constraint(source, schema="public")["constrained_columns"]
            assert keys and keys == meta.get_pk_constraint(target, schema="design_b")["constrained_columns"]
            columns = ",".join(keys)
            expected = f"SELECT {columns} FROM public.{source}"
            if source in ("requests", "request_messages"):
                types = "('medication','pickup')" if target.startswith("care_") else "('consultation','inquiry','complaint')"
                field = "id" if source == "requests" else "request_id"
                expected += f" WHERE {field} IN (SELECT id FROM public.requests WHERE type IN {types})"
            if target == "care_events":
                expected += " WHERE card_id IS NULL AND request_id IN (SELECT id FROM public.requests WHERE type IN ('medication','pickup'))"
            actual = f"SELECT {columns} FROM design_b.{target}"
            assert conn.execute(text(actual + " ORDER BY " + columns)).all() == conn.execute(
                text(expected + " ORDER BY " + columns)).all(), target
        for table, fields in (("document_chunks", "content,embedding"), ("saved_answers", "question_embedding"),
                              ("photo_faces", "embedding"), ("face_gallery", "embedding")):
            digest = f"SELECT id,md5(row({fields})::text) FROM "
            assert conn.execute(text(digest + f"design_b.{table} ORDER BY id")).all() == conn.execute(
                text(digest + f"public.{COPIES[table]} ORDER BY id")).all()
        assert set(meta.get_table_names(schema="design_b")) >= {
            "photo_cases", "note_cases", "cases", "case_items", "event_ops", "holds", "dispatches"}


def _check_tables(sql):
    for table in re.findall(r"\b(?:FROM|JOIN|INTO|UPDATE|REFERENCES|TABLE|VIEW)\s+([\w.]+)", sql, re.I):
        assert (table.startswith("design_b.") or table in {f"public.{name}" for name in IDENTITY}
                or table == "jsonb_array_elements"), table


def test_schema_and_runtime_isolation():
    for path in PACKAGE.rglob("*.sql"):
        for statement in path.read_text().split(";"):
            sql = re.sub(r"--[^\n]*", "", statement).strip()
            # 설치 시 LIKE와 원본 → 사본의 INSERT SELECT 한정으로만 예외를 둬요.
            if path.name == "schema.sql" and (match := re.match(r"(CREATE TABLE|INSERT INTO) design_b\.(\w+)\b", sql)):
                verb, target = match.groups()
                if target in COPIES:
                    keyword = "LIKE" if verb == "CREATE TABLE" else "FROM"
                    sql = sql.replace(f"{keyword} public.{COPIES[target]}", f"{keyword} design_b.{target}", 1)
            _check_tables(sql)
            assert set(re.findall(r"\bpublic\.(\w+)", sql)) <= IDENTITY
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                _check_tables(node.value)
                assert set(re.findall(r"\bpublic\.(\w+)", node.value)) <= IDENTITY
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                prefix = node.module + "." if isinstance(node, ast.ImportFrom) and node.module else ""
                for alias in node.names:
                    name = prefix + alias.name
                    if name.startswith("agents.compare."):
                        assert name.startswith("agents.compare.design_b.") or name in {
                            "agents.compare.holds",
                            "agents.compare.worker.Trace", "agents.compare.worker.Measured", "agents.compare.worker.encode"}
                    if isinstance(node, ast.ImportFrom) and node.level > 1:
                        assert name in {"worker.Trace", "worker.Measured", "worker.encode"}


def _chunks(engine, schema="design_b"):
    with engine.connect() as conn:
        return dict(conn.execute(pii_json(f"SELECT id,content FROM {schema}.document_chunks", reads=("document_chunks.content",))).all())


def test_notice_shift_and_director_confirm(engine):
    scope = SimpleNamespace(fixtures=env)
    original = _chunks(engine)
    shifted = storage.apply_action(engine, "notice_shift", scope, [])
    notice = shifted["notice"]
    assert notice["date"] == "2026-12-11" and notice["document"] == "NT-2026-36"
    current = _chunks(engine)
    assert any("2026-12-11(금)" in current[key] and "2026-12-10(목)" in original[key] for key in notice["chunks"])
    assert {k for k in current if current[k] != original[k]} <= set(notice["chunks"])
    assert _chunks(engine, "public") == original
    assert storage.apply_action(engine, "director_confirm", scope, []) == {
        "human": "director_confirm", "notice": {**notice, "date": "2026-12-10"}}
    assert _chunks(engine) == original


def test_recital_confirm_weekday_error_and_pending_correction(engine):
    original = _chunks(engine)
    changed = storage.apply_action(engine, "recital_shift", None, [])["notice"]
    assert changed["chunks"] == [30] and changed["document"] == "NT-2026-34"
    assert _chunks(engine)[30] == original[30].replace("재롱잔치는 12/18(금)", "재롱잔치는 12/17(목)")
    restored = storage.apply_action(engine, "recital_confirm", None, [])
    assert restored["human"] == "recital_confirm" and _chunks(engine) == original
    storage.apply_action(engine, "weekday_error", None, [])
    assert _chunks(engine)[30] == original[30].replace("크리스마스 행사는 12/23(수)", "크리스마스 행사는 12/23(목)")
    assert storage.apply_action(engine, "pending_correction", None, []) == {"notice": changed}
    assert "재롱잔치는 12/17(목)" in _chunks(engine)[30] and _chunks(engine, "public") == original
    with engine.connect() as conn:
        query = "SELECT draft FROM {}.cards WHERE id='bd3521c2-dd34-53b4-8210-3ccc9fe11524' AND status='pending'"
        assert conn.execute(pii_json(query.format("design_b"), reads=("cards.draft",))).scalar_one().get("purpose") == "correction"
        assert conn.execute(pii_json(query.format("public"), reads=("cards.draft",))).scalar_one().get("purpose") != "correction"


def test_withdrawal_refreshes_faces_and_candidates(engine):
    def queue():
        with engine.connect() as conn:
            return {r.id: r for r in conn.execute(text("SELECT * FROM design_b.photo_review_queue"))}

    with engine.connect() as conn:
        children = set(conn.scalars(text("""
            SELECT child_id::text FROM public.child_guardians WHERE org_id=:org AND user_id=:parent
        """), {"org": seed.ORG, "parent": seed.demo_id("4503")}))
    before = queue()
    assert storage.apply_action(engine, "face_withdrawn", None, []) == {"action": "face_withdrawn"}
    after = queue()
    affected = {k for k in before if any(f["child_id"] in children for f in before[k].faces)}
    assert affected and before.keys() == after.keys()
    assert {k for k in after if after[k].consent_missing and not before[k].consent_missing} == affected
    assert all(not after[k].publishable for k in affected)
    for row in after.values():
        assert row.ambiguous_face_count == sum(f["decision"] == "ambiguous" for f in row.faces)
        for face in row.faces:
            assert face["child_id"] not in children and all(c["child_id"] not in children for c in face["candidates"])


def test_teacher_confirm_selects_first_future_slot_in_scope():
    scope = SimpleNamespace(now=env.START, child_id="child", classroom_id="class")
    slots = [{"start": f"2026-12-09T{h}:00:00+09:00"} for h in (13, 14, 15, 16)]
    card = {"kind": "consult_slots", "child_id": "child", "classroom_id": "class", "draft": {"slots": slots}}
    other = {"slots": slots[3:]}
    history = [{}, {"cards": [dict(card, child_id="other", draft=other), dict(card, classroom_id="other", draft=other)]}]
    assert storage.apply_action(None, "teacher_confirm", scope, history) == {"human": "teacher_confirm", "selected": None}
    history.append({"cards": [card]})
    assert storage.apply_action(None, "teacher_confirm", scope, history) == {"human": "teacher_confirm", "selected": slots[2]}
