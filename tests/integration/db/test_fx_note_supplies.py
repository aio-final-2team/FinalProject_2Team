"""[TEST] 빈 마감 준비물은 반·다음 등원일의 확정 안내를 그대로 보존해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from app.api.schemas import actions
from app.api.schemas.actions import NoteDraftIn
from app.core import config, schedule, users
from app.core.errors import ApiError
from app.mock import seed
from app.modules.daily_notes import notes, review, runner, stub_writer
from app.modules.documents.parsing import parse_document
from app.modules.orchestration.scope import build_scope

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/evaluation/agent_compare/2026-12-16-150/parts"


def upload(conn, body, room=seed.CLASS_STAR, **fields):
    key = uuid4()
    values = dict(id=key, org=seed.ORG, title="[TEST] 확정 안내", effective=date(2026, 12, 1),
                  until=None, visibility="parents", status="active", ingest="succeeded") | fields
    conn.execute(text("""
        INSERT INTO documents(id,org_id,title,doc_type,source,visibility,status,ingest_status,
                              effective_from,effective_to,content_sha256)
        VALUES (:id,:org,:title,'notice','virtual',:visibility,:status,:ingest,:effective,:until,:sha)
    """), dict(values, sha=str(key)))
    for index, section in enumerate(body.split("\n\n")):
        conn.execute(text("""
            INSERT INTO document_chunks(document_id,org_id,chunk_index,location,content)
            VALUES (:id,:org,:index,:location,:body)
        """), dict(id=key, org=seed.ORG, index=index, location=f"[TEST] {index}", body=section))
    if room:
        conn.execute(text("INSERT INTO document_classrooms(document_id,org_id,classroom_id) VALUES (:id,:org,:room)"),
                     dict(id=key, org=seed.ORG, room=room))
    return key


def start(monkeypatch, day, room=seed.CLASS_STAR, design="a", supplies=""):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, tzinfo=tz)

    monkeypatch.setattr(actions, "datetime", Clock)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.setattr(notes, "dispatch", lambda *_: None)
    actor = seed.TEACHER if room == seed.CLASS_STAR else seed.TEACHER_OTHER
    teacher = users.get_user(actor)
    body = NoteDraftIn(classroom_id=room, note_date=day, activities="[TEST] 색판과 블록 놀이", supplies=supplies)
    result, created = notes.draft(teacher, body, BackgroundTasks())
    assert created
    return result["input_id"]


def saved(engine, key):
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"), dict(id=key)) == "succeeded"
        rows = conn.execute(text("SELECT * FROM daily_notes WHERE input_id=:id ORDER BY child_id"), dict(id=key)).mappings().all()
        holds = conn.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.source_id=:id AND h.released_at IS NULL
        """), dict(id=str(key))).all()
    with engine.connect() as conn:
        count = conn.scalar(text("SELECT count(*) FROM children WHERE classroom_id=(SELECT classroom_id FROM daily_note_inputs WHERE id=:id)"), dict(id=key))
    assert len(rows) == count
    return rows, holds


@pytest.mark.parametrize("fixture,day,room,expected", [
    ("b6/seed/docs/B6-NT-01.md", date(2026, 12, 14), seed.CLASS_STAR,
     ("이름을 쓴 빈 종이상자 한 개", "종이컵은 원에서 준비", "보내지 않으셔도")),
    ("b6/seed/docs/B6-NT-02.md", date(2026, 12, 15), seed.CLASS_SUN,
     ("앞치마와 색필름을 모두 원에서", "따로 보낼 준비물은 없습니다", "개인 앞치마도 보내지")),
    ("b4/seed/docs/B4-NT-01.md", date(2026, 12, 18), seed.CLASS_STAR,
     ("12/21(월)", "빈 종이봉투 한 장", "씨앗은 원에서 준비")),
])
def test_blank_supplies_preserves_confirmed_notice_for_every_child(seeded_db, monkeypatch, fixture, day, room, expected):
    parsed = parse_document((DATA / fixture).read_text())
    with seeded_db.begin() as conn:
        if room == seed.CLASS_SUN:
            conn.execute(text("""INSERT INTO children(org_id,classroom_id,display_name)
                SELECT :org,:room,'[TEST] 아이 ' || i FROM generate_series(1,19) i"""), dict(org=seed.ORG, room=room))
        key = upload(conn, "\n\n".join(c.content for c in parsed.chunks), room,
                     title=parsed.meta.title, effective=parsed.meta.effective_from)
    run = start(monkeypatch, day, room)

    def write(payload, *_args, **_kwargs):
        rows = stub_writer.write(payload)
        for row in rows:
            row["content"]["items"].append(dict(key="supplies", label="준비물", value="[TEST] 근거 없는 장난감",
                                                source=dict(type="teacher_input")))
        return rows

    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert not holds
    for row in rows:
        lines = [line for line in row["content"]["items"] if line["key"] == "supplies"]
        body = "\n".join(line["value"] for line in lines)
        assert all(word in body for word in expected), "[TEST] 확정 안내의 가정 준비·원 제공 내용이 빠졌어요"
        assert "근거 없는" not in body and "구름막극장" not in body and "색실공방" not in body
        assert all(line["source"] == dict(type="document", document_id=str(key), document_title=parsed.meta.title)
                   for line in lines)


@pytest.mark.parametrize("change,code", [("withdraw", "H3"), ("replace", None), ("weekday", "H1")])
def test_save_rechecks_document_after_writer(seeded_db, monkeypatch, change, code):
    old = "- 12/18(금) 별빛공방\n- 이름 쓴 수건은 가정에서 보내 주세요."
    new = "- 12/18(금) 별빛공방\n- 수건은 원에서 준비하니 가정에서 보내지 마세요."
    with seeded_db.begin() as conn:
        doc = upload(conn, old)
    run = start(monkeypatch, date(2026, 12, 17))

    def write(payload, *_args, **_kwargs):
        assert "이름 쓴 수건" in payload["supplies"]
        with seeded_db.begin() as conn:
            if change == "withdraw":
                conn.execute(text("UPDATE documents SET status='superseded' WHERE id=:id"), dict(id=doc))
            else:
                conn.execute(text("UPDATE document_chunks SET content=:body WHERE document_id=:id"),
                             dict(id=doc, body=new if change == "replace" else new.replace("(금)", "(목)")))
        rows = stub_writer.write(payload)
        for row in rows:
            row["open_checks"] = []
        return rows

    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert holds == ([code] if code else [])
    for row in rows:
        body = "\n".join(line["value"] for line in row["content"]["items"] if line["key"] == "supplies")
        assert body == (new if change == "replace" else "")
        assert any(c["item_key"] == "supplies" for c in row["open_checks"]) == bool(code)


def test_legacy_blank_input_and_writer_lines_survive_design_switch(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        upload(conn, "- 12/18(금) 별빛공방\n- 종이봉투를 보내 주세요.")
    run = start(monkeypatch, date(2026, 12, 17), design="legacy")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    expected = []

    def write(payload, *_args, **_kwargs):
        assert payload["supplies"] == ""
        rows = stub_writer.write(payload)
        for row in rows:
            row["content"]["items"].append(dict(key="supplies", label="준비물", value="[TEST] 작성기 안내",
                                                source=dict(type="teacher_input")))
        expected.extend(rows)
        return rows

    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert not holds
    assert {str(r["child_id"]): r["content"] for r in rows} == {r["child_id"]: r["content"] for r in expected}


@pytest.mark.parametrize("day,body,expected", [
    (date(2026, 12, 9), "- 12/10(목) 과학관 견학" +
     "\n- 물병·운동화·원가방을 챙겨 주세요. 도시락은 원에서 준비합니다.", ("물병", "운동화", "원가방", "도시락은 원에서")),
    (date(2026, 12, 17), "## 일시\n- 일시: 2026년 12월 18일(금) 재롱잔치\n\n## 준비\n- 의상은 원에서 준비합니다. 흰 양말만 챙겨 주세요.",
     ("의상은 원에서", "흰 양말만")),
])
def test_corrected_notice_keeps_separate_preparation_section(seeded_db, monkeypatch, day, body, expected):
    with seeded_db.begin() as conn:
        upload(conn, body)
        upload(conn, body.replace("목", "화").replace("금", "수"), status="superseded")
    run = start(monkeypatch, day)
    monkeypatch.setattr(runner, "_write", lambda payload, *_args, **_kwargs: stub_writer.write(payload))
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert not holds
    assert all(all(word in "\n".join(line["value"] for line in row["content"]["items"] if line["key"] == "supplies")
                   for word in expected) for row in rows)


def target(conn):
    return build_scope(conn, seed.ORG, users.get_user(seed.TEACHER), classroom_id=seed.CLASS_STAR)


def test_only_public_active_applicable_notices_are_used(seeded_db):
    day = date(2026, 12, 17)
    with seeded_db.begin() as conn:
        upload(conn, "- 12/18(금) 별빛공방\n- [TEST] 올바른 안내")
        for options in (dict(room=seed.CLASS_SUN), dict(effective=day + timedelta(days=2)),
                        dict(until=day), dict(visibility="staff"), dict(status="conflict_pending"),
                        dict(status="superseded"), dict(ingest="failed")):
            upload(conn, "- 12/18(금) 다른공방\n- [TEST] 범위 밖 안내", **options)
        lines, hold = review.supplies_lines(conn, target(conn), day, "")
    assert hold is None and len(lines) == 1
    assert "올바른 안내" in lines[0]["value"] and "범위 밖" not in str(lines)


def test_next_attendance_skips_weekends_and_configured_holidays(seeded_db, monkeypatch):
    monkeypatch.setattr(schedule, "settings", replace(schedule.settings, holidays=frozenset({date(2026, 12, 21)})))
    with seeded_db.begin() as conn:
        upload(conn, "- 12/21(월) 휴일공방\n- [TEST] 휴일 준비물")
        upload(conn, "- 12/22(화) 별빛공방\n- [TEST] 다음 등원 준비물")
        lines, hold = review.supplies_lines(conn, target(conn), date(2026, 12, 18), "")
    assert hold is None and len(lines) == 1 and "다음 등원" in lines[0]["value"]


@pytest.mark.parametrize("other_type", ["notice", "schedule"])
def test_conflicting_event_dates_hold_instead_of_publishing(seeded_db, other_type):
    with seeded_db.begin() as conn:
        upload(conn, "- 12/18(금) 별빛공방\n- 가정에서 수건을 보내 주세요.")
        other = upload(conn, "- 12/21(월) 별빛공방\n- 원에서 수건을 준비합니다.")
        conn.execute(text("UPDATE documents SET doc_type=:kind WHERE id=:id"), dict(id=other, kind=other_type))
        lines, hold = review.supplies_lines(conn, target(conn), date(2026, 12, 17), "")
    assert lines == [] and hold.code == "H1"


def test_final_notice_lock_protects_until_save_transaction_ends(seeded_db):
    with seeded_db.begin() as conn:
        doc = upload(conn, "- 12/18(금) 별빛공방\n- 원에서 수건을 준비합니다.")
    with seeded_db.connect() as checking, seeded_db.connect() as editing, ThreadPoolExecutor(1) as pool:
        pid = editing.scalar(text("SELECT pg_backend_pid()"))
        editing.rollback()
        lines, hold = review.supplies_lines(checking, target(checking), date(2026, 12, 17), "", lock=True)
        assert lines and hold is None

        def withdraw():
            with editing.begin():
                editing.execute(text("SET LOCAL lock_timeout='10s'"))
                editing.execute(text("UPDATE documents SET status='superseded' WHERE id=:id"), dict(id=doc))

        future = pool.submit(withdraw)
        try:
            until = monotonic() + 5
            while not checking.scalar(text("SELECT pg_backend_pid()=ANY(pg_blocking_pids(:pid))"), dict(pid=pid)):
                assert not future.done() and monotonic() < until, "[TEST] 문서 변경이 저장 검증 잠금을 기다리지 않아요"
                sleep(.01)
        finally:
            checking.rollback()
        future.result(timeout=10)


def test_confirmed_closed_day_reaches_note_writer_payload(seeded_db):
    with seeded_db.begin() as conn:
        document_id = upload(conn, "[TEST] 12월 29일 휴원", room=None)
        conn.execute(text("""
            INSERT INTO org_events(org_id,document_id,title,date,closed,confirmed_by)
            VALUES (:org,:document,'[TEST] 휴원',:day,true,:teacher)
        """), dict(org=seed.ORG, document=document_id, day=date(2026, 12, 29), teacher=seed.TEACHER))
    with seeded_db.connect() as conn:
        entry = dict(id=uuid4(), org_id=seed.ORG, classroom_id=seed.CLASS_STAR, author_id=seed.TEACHER,
                     note_date=date(2026, 12, 28), activities="[TEST] 놀이", supplies="내일 원복 입혀 보내세요",
                     child_memos=[], activity_items=[])
        payload = runner._payload(conn, entry)
    assert payload["next_school_day"] == "2026-12-30"


def test_confirmed_closed_tomorrow_blocks_unchecked_note_send(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        document_id = upload(conn, "[TEST] 12월 29일 휴원", room=None)
        conn.execute(text("""
            INSERT INTO org_events(org_id,document_id,title,date,closed,confirmed_by)
            VALUES (:org,:document,'[TEST] 휴원',:day,true,:teacher)
        """), dict(org=seed.ORG, document=document_id, day=date(2026, 12, 29), teacher=seed.TEACHER))
    run = start(monkeypatch, date(2026, 12, 28), supplies="[TEST] 내일 원복 입혀 보내세요")
    monkeypatch.setattr(runner, "_write", lambda payload, *_args, **_kwargs: stub_writer.write(payload))
    runner.run_daily_note_drafts(run)
    rows, _ = saved(seeded_db, run)
    assert all(any(check["kind"] == "date_check" and check["item_key"] == "supplies"
                   for check in row["open_checks"]) for row in rows)
    with pytest.raises(ApiError) as blocked:
        notes.send(users.get_user(seed.TEACHER), type("Send", (), {"classroom_id": seed.CLASS_STAR, "note_date": date(2026, 12, 28)})())
    assert blocked.value.code == "NOTE_BATCH_BLOCKED"
