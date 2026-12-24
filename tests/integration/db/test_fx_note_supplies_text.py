"""[TEST] 알림장 준비물 줄을 다듬은 글로 저장해요. 실제 모델 대신 가짜를 끼우고 저장 길은 그대로 지나요."""

import json
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from agents import ask as door, supplies
from app.core import config
from app.modules.daily_notes import runner, stub_writer
from tests.integration.db.test_daily_notes_runner import draft, teacher as teacher
from tests.integration.db.test_fx_note_supplies import saved, start, upload
from tests.integration.db.test_mt_supplies_edit_rate import edits, send_all


class Fake:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    def json(self, system, user):
        data = json.loads(user)
        self.sent.append(data)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(data) if callable(self.reply) else self.reply


@pytest.fixture
def ai(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))
    monkeypatch.setattr(runner, "_write", lambda payload, *_args, **_kwargs: stub_writer.write(payload))

    def use(reply):
        fake = Fake(reply)
        monkeypatch.setattr(supplies, "ask", lambda *args, model=None: door.ask(*args, model=fake))
        return fake
    return use


def supplies_of(row):
    return [line for line in row["content"]["items"] if line["key"] == "supplies"]


def test_teacher_line_is_polished_once_and_sending_it_is_not_an_edit(db_client, teacher, seeded_db, ai):
    fake = ai({"text": "내일 체육복을 보내 주세요."})
    assert draft(db_client, teacher, supplies="내일 체육복").status_code == 202
    assert fake.sent == [{"kind": "teacher_input", "text": "내일 체육복"}]  # 아이마다가 아니라 한 번
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT content,ai_original FROM daily_notes")).mappings().all()
    assert len(rows) == 20
    for row in rows:
        assert supplies_of(row) == [dict(key="supplies", label="준비물", value="내일 체육복을 보내 주세요.",
                                         source=dict(type="teacher_input"))]
        assert supplies_of(dict(content=row["ai_original"])) == supplies_of(row)
    send_all(db_client, teacher)
    assert {(r["unchanged"], r["edit_distance"]) for r in edits(seeded_db).values()} == {(True, 0)}


def test_teacher_words_stay_when_ai_fails(db_client, teacher, seeded_db, ai):
    ai(TimeoutError("[TEST]"))
    assert draft(db_client, teacher, supplies="수건 2장").status_code == 202
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT content,open_checks FROM daily_notes")).mappings().all()
    assert len(rows) == 20
    assert all([line["value"] for line in supplies_of(row)] == ["수건 2장"] and not row["open_checks"] for row in rows)


DAY, NOTICE = date(2026, 12, 17), "- 12/18(금) 별빛공방\n- 이름 쓴 수건을 보내 주세요.\n- 장소: 2층 강당"


@pytest.mark.parametrize("reply,expected,checked", [
    ({"needed": True, "text": "12/18(금) 별빛공방에 이름 쓴 수건을 보내 주세요."},
     ["12/18(금) 별빛공방에 이름 쓴 수건을 보내 주세요."], False),
    ({"needed": False, "text": ""}, [], False),  # 행사 안내만 있으면 줄을 만들지 않아요
    ({"needed": True, "text": "12/19(토) 수건"}, [NOTICE], True),  # 없던 날짜는 받지 않고 원문 + 확인
])
def test_notice_line_keeps_what_to_bring(seeded_db, monkeypatch, ai, reply, expected, checked):
    with seeded_db.begin() as conn:
        doc = upload(conn, NOTICE)
    fake = ai(reply)
    run = start(monkeypatch, DAY)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert not holds and len(fake.sent) == 1 and fake.sent[0]["kind"] == "document"
    for row in rows:
        assert [line["value"] for line in supplies_of(row)] == expected
        assert all(line["source"]["type"] == "document" and line["source"]["document_id"] == str(doc)
                   for line in supplies_of(row))
        assert [(c["item_key"], c["kind"]) for c in row["open_checks"]] == ([("supplies", "check_failed")] if checked else [])


def test_notice_changed_before_save_is_saved_as_written(seeded_db, monkeypatch, ai):
    new = "- 12/18(금) 별빛공방\n- 수건은 원에서 준비하니 보내지 마세요."
    with seeded_db.begin() as conn:
        doc = upload(conn, NOTICE)

    def reply(data):
        # 다듬는 사이에 통신문이 바뀌어요. 저장 때 다시 읽은 원문은 표에 없어요.
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE document_chunks SET content=:body WHERE document_id=:id"), dict(id=doc, body=new))
        return {"needed": True, "text": "12/18(금) 이름 쓴 수건을 보내 주세요."}

    ai(reply)
    run = start(monkeypatch, DAY)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert not holds
    assert all([line["value"] for line in supplies_of(row)] == [new] for row in rows)
