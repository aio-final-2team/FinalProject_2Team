"""[TEST] A에서 질문 날짜의 발송본·관찰 기록과 반 문서를 한 회신에 인용한다."""

from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.graphs.answer import WEEKDAYS
from app.mock import seed
from app.modules.daily_notes import ports as notes
from tests.integration.db.test_a_reply import model, run, start
from tests.integration.db.test_a_sources import EVENT, PARENT, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import lookup, stored
from tests.integration.db.test_pr2fix_d import add_note, add_record

DAY = TODAY - timedelta(days=5)
STAMP = f"{DAY.month}월 {DAY.day}일"


def test_sent_note_observation_and_notice_without_care(seeded_db, monkeypatch):
    note_q = f"{STAMP} 보내신 글에서 더 챙기라고 한 옷"
    record_day = TODAY - timedelta(days=3)
    record_q = f"{WEEKDAYS[record_day.weekday()]}요일에 만든 것"
    question = f"[TEST] {note_q}과 {record_q}, {EVENT} 준비물도 알려 주세요."
    upload(f"{EVENT} 준비물은 물통")
    upload(f"{EVENT} 다른 반 준비물", [seed.CLASS_SUN])
    with seeded_db.begin() as conn:
        note = add_note(conn, DAY)
        conn.execute(text("""UPDATE daily_notes SET content='{"items":[{"value":"여벌 셔츠"}]}' WHERE id=:id"""),
                     dict(id=note))
        record = add_record(conn, record_day)
        add_record(conn, DAY)
        rid = start(conn, body=question)
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        doc = next((c for c in seen if "준비물은 물통" in c["content"]), None)
        if not doc or not any(c.get("note_id") for c in seen):
            return dict(text="", evidence=[], no_evidence=True)
        return dict(text="여벌 셔츠를 부탁드렸고 블록 놀이를 했어요. 나들이에는 물통이 필요해요.", evidence=[
            dict(chunk_id=None, source="daily_note", note_id=str(note), quote="여벌 셔츠"),
            dict(chunk_id=None, source="daily_record", record_id=str(record), quote="블록 놀이"),
            dict(chunk_id=doc["chunk_id"], quote="준비물은 물통"),
        ])

    calls = [lookup(note_q, "daily_notes", date=str(DAY)), lookup(record_q, "child_records", date=str(record_day)),
             lookup(EVENT, "documents", doc_type="notice", query=EVENT)]
    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": calls}))
    assert [r["note_id"] for r in seen if "note_id" in r] == [str(note)]
    assert [r["record_id"] for r in seen if "record_id" in r] == [str(record)]
    assert "다른 반" not in str(seen) and not result.holds and not result.reports
    with seeded_db.connect() as conn:
        card = stored(conn, rid)
        assert card["draft"]["note_evidence"][0]["note_date"] == str(DAY)
        assert card["draft"]["record_evidence"][0]["record_date"] == str(record_day)
        assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == "준비물은 물통"


@pytest.mark.parametrize("planned", [True, False])
def test_friend_observation_is_cited_only_when_the_day_was_picked(seeded_db, monkeypatch, planned):
    question = "[TEST] 오늘 친구한테 무슨 놀이를 설명했나요?"
    with seeded_db.begin() as conn:
        ref = add_record(conn, TODAY)
        rid = start(conn, body=question)
    plan = [lookup(question, "child_records", date=str(TODAY))] if planned else []

    def write(data):
        assert any(c.get("record_id") == str(ref) for c in data["chunks"]) == planned
        return dict(text="블록 놀이예요.", evidence=[
            dict(chunk_id=None, source="daily_record", record_id=str(ref), quote="블록 놀이")])

    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": plan}))
    with seeded_db.connect() as conn:
        draft = stored(conn, rid)["draft"]
    if planned:
        assert not result.holds and draft["record_evidence"][0]["record_id"] == str(ref)
    else:  # 고정 검색은 원 자료만 찾는다. 어느 날인지 정한 사람이 없으면 아이 기록을 열지 않는다
        assert [h.code for h in result.holds] == ["H3"] and "record_evidence" not in draft


@pytest.mark.parametrize("child", [seed.CHILD, seed.demo_id("503")])
def test_child_id_from_ai_never_changes_whose_record_is_read(seeded_db, monkeypatch, child):
    """AI가 아이 번호를 덧붙여도 물은 아이의 그날 기록을 읽는다. 같은 반 다른 아이의 번호여도 그 아이 기록은 안 나온다."""
    question = f"[TEST] {STAMP}에 무슨 놀이를 했나요?"
    with seeded_db.begin() as conn:
        mine, other = add_record(conn, DAY), add_record(conn, DAY)
        conn.execute(text("UPDATE daily_records SET child_id=:child, body='[TEST] 모래 놀이' WHERE id=:id"),
                     dict(child=seed.demo_id("503"), id=other))
        rid = start(conn, body=question)
    read = Mock(wraps=notes.child_records)
    monkeypatch.setattr(notes, "child_records", read)
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        return dict(text="블록 놀이를 했어요.", evidence=[
            dict(chunk_id=None, source="daily_record", record_id=str(mine), quote="블록 놀이")])

    model(monkeypatch, write)
    run(seeded_db, rid, Reader({"care_sources": [lookup(question, "child_records", date=str(DAY), child_id=str(child))]}))
    assert {(call.args[-2].child_id, call.args[-1]) for call in read.call_args_list} == {(seed.CHILD, DAY)}
    assert [c["record_id"] for c in seen if "record_id" in c] == [str(mine)] and "모래" not in str(seen)


@pytest.mark.parametrize("wrong_room", [True, False])
def test_no_substitution_for_unavailable_day(seeded_db, monkeypatch, wrong_room):
    question = f"[TEST] {STAMP} 친구하고 놀던 얘기와 보내신 글을 다시 알려 주세요."
    with seeded_db.begin() as conn:
        note = add_note(conn, DAY)
        record = add_record(conn, DAY)
        if wrong_room:
            conn.execute(text("UPDATE daily_note_inputs SET classroom_id=:room WHERE note_date=:day"),
                         dict(room=seed.CLASS_SUN, day=DAY))
            conn.execute(text("UPDATE daily_records SET classroom_id=:room WHERE id=:id"),
                         dict(room=seed.CLASS_SUN, id=record))
        else:
            conn.execute(text("UPDATE daily_notes SET status='ready',sent_at=NULL WHERE id=:id"), dict(id=note))
            conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE id=:id"), dict(id=record))
        rid = start(conn, body=question)
        for read in (notes.child_records, notes.daily_notes):
            with pytest.raises(PermissionError):
                read(conn, uuid4(), PARENT, DAY)
    calls = []
    for name in ("daily_notes", "child_records"):
        calls.append(lookup(question, name, date=str(DAY)))
        monkeypatch.setattr(notes, name, Mock(wraps=getattr(notes, name)))
    seen = []

    def write(data):
        seen.extend(data["chunks"])
        return dict(text="", evidence=[], no_evidence=True)

    model(monkeypatch, write)
    result, = run(seeded_db, rid, Reader({"care_sources": calls}))
    for read in (notes.child_records, notes.daily_notes):
        assert [call.args[-1] for call in read.call_args_list] == [DAY]
    assert not any(c.get("source") in ("daily_note", "daily_record") for c in seen)
    assert [h.code for h in result.holds] == ["H3"]
    assert not result.cards[0].payload["evidence"] and not result.cards[0].payload["text"]
