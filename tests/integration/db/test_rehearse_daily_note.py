"""알림장 시연 리허설 스크립트를 DB 모드로 끝까지 돌린다(tools/rehearse_daily_note.py).

대역 작성기와, 가짜 모델을 붙인 실제 그래프 두 경우 모두 지아 한 명 때문에 반 발송이 막혔다가 풀려야 한다.
"""

from dataclasses import replace
from datetime import datetime
import json

import pytest

from agents.llm import OpenAIModel
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import runner, stub_writer
from db.seeds.demo import seed_demo
from tests.integration.db.test_daily_note_graph_writer import side_answer
from tests.integration.db.test_daily_notes_runner import set_writer
from tools.rehearse_daily_note import EDITED_LINE, rehearse


@pytest.fixture
def client(db_client, seeded_db):
    # 시연 날 아침처럼 보호자 요청 날짜를 오늘로 옮긴다.
    with seeded_db.begin() as connection:
        seed_demo(connection, refresh_note_requests=True)
    return db_client


def run(client):
    lines = []
    summary = rehearse(client, "teacher01", "demo1234", datetime.now(KST).date().isoformat(), out=lines.append)
    assert [line[:4] for line in lines if line.startswith("[")] == [f"[{n}] " if n < 10 else "[10]" for n in range(1, 11)]
    return summary


def test_rehearsal_with_stub_writer_blocks_on_jia_then_sends_whole_class(client, monkeypatch):
    def write(payload):
        rows = stub_writer.write(payload)
        child = next(row for row in rows if row["child_id"] == str(seed.CHILD))
        child["open_checks"].append(dict(id="observation-date", item_key="child", kind="date_check",
                                         problem="[TEST] 관찰 날짜를 확인해 주세요", sentence=EDITED_LINE))
        return rows

    set_writer(monkeypatch, write)
    summary = run(client)
    assert summary["flagged"] == {"하늘": ["date_check", "sensitive"],
                                  "지아": ["sensitive", "sensitive"], "지안": ["other_child"]}
    # 대역의 건강 메모 확인과 코드가 만든 투약 줄 확인은 서로 다른 줄에 남아요.
    assert summary["blocked"] == {"지아": ["sensitive", "sensitive"]}
    assert summary["sent_count"] == 20
    assert summary["parent_notes"] == [("하늘", "sent")] and summary["parent_child_lines"] == [EDITED_LINE]


def test_rehearsal_with_graph_blocks_on_jia_even_when_checker_finds_nothing(client, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("[TEST] 실제 모델 호출 금지")

    class FakeModel:
        def __init__(self, answer):
            self.answer = answer

        def json(self, system, user):
            value = json.loads(user)
            reply = side_answer(system, value)
            return self.answer(value) if reply is None else reply

    # 자료 AI는 메모·요청을 그대로 옮기고 일반 검사는 아무것도 짚지 않는다. 남는 항목은 코드 규칙과 이름 다시 묻기가 만든다.
    def echo(value):
        return {"child": value["child_memo"] or None,
                "requests": [{"request_id": r["request_id"], "value": r["text"]} for r in value["requests"]]}

    models = {"DOCUMENT": FakeModel(echo), "CHECKER": FakeModel(lambda value: {"checks": []})}
    monkeypatch.setattr(OpenAIModel, "json", forbidden)
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: models[role])
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))
    summary = run(client)
    # 지아는 투약 요청, 지안은 메모의 다른 아이 이름(지아) 때문에 걸린다.
    assert summary["flagged"] == {"지아": ["sensitive"], "지안": ["other_child"]}
    assert summary["blocked"] == {"지아": ["sensitive"]}
    assert summary["sent_count"] == 20
