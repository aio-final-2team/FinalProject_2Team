"""[TEST] 알림장 준비물 줄을 다듬은 글로 저장해요. 실제 모델 대신 가짜를 끼우고 저장 길은 그대로 지나요."""

import json
from dataclasses import replace
from datetime import date, datetime

import pytest
from sqlalchemy import text

from agents import ask as door, supplies
from app.core import config
from app.core.schedule import KST
from app.modules.daily_notes import runner, stub_writer, supplies as supplies_input
from tests.integration.db.test_daily_notes_runner import draft, teacher as teacher
from tests.integration.db.test_fx_note_supplies import saved, start, target, upload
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
    fake = ai({"lines": [dict(no=1, text="내일 체육복을 보내 주세요.", conflict=False, evidence=[])]})
    assert draft(db_client, teacher, supplies="내일 체육복").status_code == 202
    sent, = fake.sent  # 아이마다가 아니라 한 번
    assert (sent["kind"], sent["teacher_lines"]) == ("teacher_input", [{"no": 1, "text": "내일 체육복"}])
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT content,ai_original FROM daily_notes")).mappings().all()
    assert len(rows) == 20
    for row in rows:
        assert supplies_of(row) == [dict(key="supplies", label="준비물", value="내일 체육복을 보내 주세요.",
                                         source=dict(type="teacher_input"))]
        assert supplies_of(dict(content=row["ai_original"])) == supplies_of(row)
    send_all(db_client, teacher)
    assert {(r["unchanged"], r["edit_distance"]) for r in edits(seeded_db).values()} == {(True, 0)}


@pytest.mark.parametrize("noticed", [False, True])
def test_teacher_words_stay_when_ai_fails(db_client, teacher, seeded_db, ai, open_days, noticed):
    if noticed:
        with seeded_db.begin() as conn:
            upload(conn, "[TEST] 별빛공방 수건", effective=date(2026, 1, 1))
    ai(TimeoutError("[TEST]"))
    assert draft(db_client, teacher, supplies="수건 2장").status_code == 202
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT content,open_checks FROM daily_notes")).mappings().all()
        documents = supplies_input.material(conn, target(conn), datetime.now(KST).date(), "수건 2장")["documents"]
    assert len(rows) == 20 and all([line["value"] for line in supplies_of(row)] == ["수건 2장"] for row in rows)
    # 견줄 통신문이 있는데 못 봤으면 확인을 붙이고, 견줄 것이 없으면 조용히 지나간다.
    kinds = {tuple(c["kind"] for c in row["open_checks"] if c["item_key"] == "supplies") for row in rows}
    assert kinds == {("check_failed",) if documents else ()} and (documents or not noticed)


DAY, NOTICE = date(2026, 12, 17), "- 12/18(금) 별빛공방\n- 이름 쓴 수건을 보내 주세요.\n- 장소: 2층 강당"


def answer(data, written, conflict=False):
    """원문에서 근거 줄 번호를 찾아 답해요."""
    evidence = [line["no"] for doc in data["documents"] for line in doc["lines"] if "별빛공방" in line["text"] or "수건" in line["text"]]
    return {"items": [dict(text=written, evidence=evidence, conflict=conflict)] if written else []}


@pytest.mark.parametrize("written,conflict,code,kinds", [
    ("12/18(금) 별빛공방에 이름 쓴 수건을 보내 주세요.", False, None, []),
    ("", False, None, []),  # 행사 안내만 있으면 줄을 만들지 않아요
    ("12/18(금) 별빛공방에 이름 쓴 수건을 보내 주세요.", None, "H1", ["date_check"]),  # AI도 모르겠다고 하면 선생님이 봐요
    ("12/19(토) 수건", False, "H3", ["check_failed"]),  # 원문에 없는 날짜는 받지 않아요
])
def test_notice_line_keeps_what_to_bring(seeded_db, monkeypatch, ai, written, conflict, code, kinds):
    with seeded_db.begin() as conn:
        doc = upload(conn, NOTICE)
    fake = ai(lambda data: answer(data, written, conflict))
    run = start(monkeypatch, DAY)
    runner.run_daily_note_drafts(run)
    rows, holds = saved(seeded_db, run)
    assert holds == ([code] if code else []) and {sent["kind"] for sent in fake.sent} == {"document"}
    assert len(fake.sent) == (2 if code == "H3" else 1)  # 형식이 틀리면 한 번만 다시 물어요
    for row in rows:
        assert [line["value"] for line in supplies_of(row)] == ([] if code == "H3" or not written else [written])
        assert all(line["source"]["type"] == "document" and line["source"]["document_id"] == str(doc)
                   for line in supplies_of(row))
        assert [c["kind"] for c in row["open_checks"] if c["item_key"] == "supplies"] == kinds
