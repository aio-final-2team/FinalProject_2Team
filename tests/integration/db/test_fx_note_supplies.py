"""[TEST] 준비물은 반·다음 등원일에 맞는 확정 안내만 AI에게 보내고, 정한 줄을 모든 아이에게 같게 저장해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from agents import supplies as ai
from app.api.schemas import actions
from app.api.schemas.actions import NoteDraftIn
from app.core import config, schedule, users
from app.core.errors import ApiError
from app.mock import seed
from app.modules.daily_notes import notes, runner, stub_writer, supplies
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


def supplies_ai(monkeypatch, read):
    """준비물 AI가 읽은 자료(material)를 받아 줄을 돌려주는 가짜예요."""
    decide = supplies.decide
    monkeypatch.setattr(ai, "read", lambda material, about: read(material))
    monkeypatch.setattr(supplies, "decide", lambda material, payload, live: decide(material, payload, live=True))


def notice_lines(*words):
    """다음 등원일 것을 정한 말이 든 줄만 골라 준비물로 옮기는 답이에요."""
    def read(material):
        return [dict(value="\n".join(found), conflict=False, quotes=found, document_id=doc["document_id"], document_title=doc["title"])
                for doc in material["documents"]
                if (found := [line for line in doc["content"].splitlines() if any(word in line for word in words)])]
    return read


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
def test_blank_supplies_reads_the_whole_notice_for_every_child(seeded_db, monkeypatch, fixture, day, room, expected):
    parsed = parse_document((DATA / fixture).read_text())
    with seeded_db.begin() as conn:
        if room == seed.CLASS_SUN:
            conn.execute(text("""INSERT INTO children(org_id,classroom_id,display_name)
                SELECT :org,:room,'[TEST] 아이 ' || i FROM generate_series(1,19) i"""), dict(org=seed.ORG, room=room))
        key = upload(conn, "\n\n".join(c.content for c in parsed.chunks), room,
                     title=parsed.meta.title, effective=parsed.meta.effective_from)
    asked = []

    def read(material):
        asked.append(material)
        return notice_lines(*expected)(material)

    supplies_ai(monkeypatch, read)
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
    assert not holds and len(asked) == 1  # 아이마다가 아니라 반에서 한 번
    doc = next(d for d in asked[0]["documents"] if d["document_id"] == str(key))
    assert all(c.content.strip() in doc["content"] for c in parsed.chunks), "[TEST] 통신문 일부를 골라 보냈어요"
    for row in rows:
        lines = [line for line in row["content"]["items"] if line["key"] == "supplies"]
        body = "\n".join(line["value"] for line in lines)
        assert all(word in body for word in expected) and "근거 없는" not in body
        assert all(line["source"] == dict(type="document", document_id=str(key), document_title=parsed.meta.title)
                   for line in lines)


@pytest.mark.parametrize("change", ["withdraw", "replace", None])
@pytest.mark.parametrize("written", ["", "이름 쓴 수건"])
def test_notice_changed_while_writing_goes_to_the_teacher(seeded_db, monkeypatch, change, written):
    old = "- 12/18(금) 별빛공방\n- 이름 쓴 수건은 가정에서 보내 주세요."
    new = "- 12/18(금) 별빛공방\n- 수건은 원에서 준비하니 가정에서 보내지 마세요."
    with seeded_db.begin() as conn:
        doc = upload(conn, old)
    supplies_ai(monkeypatch, lambda material: [dict(value=written, conflict=False, quotes=[])] if written else
                notice_lines("수건")(material))
    run = start(monkeypatch, date(2026, 12, 17), supplies=written)

    def write(payload, *_args, **_kwargs):
        assert "이름 쓴 수건" in payload["supplies"]  # 정한 줄로 초안을 쓰고 검사한다
        with seeded_db.begin() as conn:
            if change == "withdraw":
                conn.execute(text("UPDATE documents SET status='superseded' WHERE id=:id"), dict(id=doc))
            elif change:
                conn.execute(text("UPDATE document_chunks SET content=:body WHERE document_id=:id"), dict(id=doc, body=new))
        rows = stub_writer.write(payload)
        for row in rows:
            row["open_checks"] = []
        return rows

    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert holds == (["H3"] if change else [])
    for row in rows:
        body = [line["value"] for line in row["content"]["items"] if line["key"] == "supplies"]
        # 이미 바뀐 통신문에서 만든 줄은 빼고, 선생님이 쓴 글은 남긴다.
        assert body == ([written] if written else [] if change else ["- 이름 쓴 수건은 가정에서 보내 주세요."])
        assert [c["kind"] for c in row["open_checks"] if c["item_key"] == "supplies"] == (["check_failed"] if change else [])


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


def target(conn):
    return build_scope(conn, seed.ORG, users.get_user(seed.TEACHER), classroom_id=seed.CLASS_STAR)


def test_only_public_active_applicable_documents_are_sent_whole(seeded_db):
    day = date(2026, 12, 17)
    # 행사 줄과 준비 줄이 다른 절에 있어도 문서 전체가 한 덩어리로 간다.
    body = "## 일시\n- 12/18(금) 별빛공방\n\n## 준비\n- [TEST] 흰 양말만 챙겨 주세요."
    with seeded_db.begin() as conn:
        upload(conn, body)
        plan = upload(conn, "- 12/21(월) 별빛공방\n- [TEST] 일정표")
        conn.execute(text("UPDATE documents SET doc_type='schedule' WHERE id=:id"), dict(id=plan))
        for options in (dict(room=seed.CLASS_SUN), dict(effective=day + timedelta(days=2)),
                        dict(until=day), dict(visibility="staff"), dict(status="conflict_pending"),
                        dict(status="superseded"), dict(ingest="failed")):
            upload(conn, "- 12/18(금) 다른공방\n- [TEST] 범위 밖 안내", **options)
        found = [doc for doc in supplies.material(conn, target(conn), day, "")["documents"] if "[TEST]" in doc["content"]]
    assert sorted((doc["source"], doc["content"].strip()) for doc in found) == [
        ("notice", body.replace("\n\n", "\n")), ("schedule", "- 12/21(월) 별빛공방\n- [TEST] 일정표")]


def test_no_supplies_words_ask_nothing(seeded_db):
    with seeded_db.begin() as conn:
        upload(conn, "- 12/18(금) 별빛공방\n- 수건을 보내 주세요.")
        assert supplies.material(conn, target(conn), date(2026, 12, 17), " 없음 ") is None


def test_next_attendance_skips_weekends_and_configured_holidays(seeded_db, monkeypatch):
    monkeypatch.setattr(schedule, "settings", replace(schedule.settings, holidays=frozenset({date(2026, 12, 21)})))
    with seeded_db.begin() as conn:
        found = supplies.material(conn, target(conn), date(2026, 12, 18), "")
    assert (found["day"], found["following"]) == ("2026-12-18", "2026-12-22")


def test_final_notice_lock_protects_until_save_transaction_ends(seeded_db):
    with seeded_db.begin() as conn:
        doc = upload(conn, "- 12/18(금) 별빛공방\n- 원에서 수건을 준비합니다.")
    with seeded_db.connect() as checking, seeded_db.connect() as editing, ThreadPoolExecutor(1) as pool:
        pid = editing.scalar(text("SELECT pg_backend_pid()"))
        editing.rollback()
        assert supplies.material(checking, target(checking), date(2026, 12, 17), "", lock=True)["documents"]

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


def test_schedule_only_material_becomes_a_note_supplies_line(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        doc = upload(conn, "[TEST] 12/18 준비물은 물통")
        conn.execute(text("UPDATE documents SET doc_type='schedule' WHERE id=:id"), dict(id=doc))
    seen = []

    def read(material):
        seen.extend(material["documents"])
        return notice_lines("물통")(material)

    supplies_ai(monkeypatch, read)
    monkeypatch.setattr(runner, "_write", lambda payload, *_args, **_kwargs: stub_writer.write(payload))
    key = start(monkeypatch, date(2026, 12, 17))
    runner.run_daily_note_drafts(key)
    rows, _ = saved(seeded_db, key)
    assert seen and {d["source"] for d in seen} == {"schedule"}
    assert all(any(line["key"] == "supplies" and "물통" in line["value"]
                   for line in row["content"]["items"]) for row in rows)
