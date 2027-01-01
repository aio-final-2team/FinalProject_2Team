"""[TEST] 투약·귀가를 보낸 뒤 보호자가 이어 쓴 마지막 글이 교직원 목록과 AI 답에 칸보다 먼저 보여요. 임시 DB에서 봐요."""

import json

import pytest

from app.core.staff_ask import care_answer
from app.mock import seed
from app.modules.requests import last_word
from app.modules.requests.ports import open_care
from tests.integration.db.test_care_day import BASE, decide, row, submit
from tests.integration.db.test_care_read import Reader, listed, login

BUS = "[TEST] 오늘 아빠가 못 갑니다. 직접 하원은 취소하고 버스 태워 주세요. 이게 최종입니다."


@pytest.fixture
def sent(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 아빠 · 16:00", pickup_name="[TEST] 김하늘아빠", pickup_relation="아빠", pickup_time="16:00")
    return rid.json()["request"]["id"]


def say(client, rid, body=BUS):
    result = client.post(f"{BASE}/requests/{rid}/messages", headers=login(client, "parent01"), json={"body": body})
    assert result.status_code == 201, result.text


def edit(client, rid, **fields):
    result = client.patch(f"{BASE}/requests/{rid}/care", headers=login(client, "parent01"),
                          json={"version": listed(client, rid)["version"], **fields})
    assert result.status_code == 200, result.text
    return result.json()


def told(client):
    from app.core import users
    from app.core.db import transaction
    with transaction() as conn:
        teacher = users.get_user(seed.TEACHER, conn)
    return care_answer(open_care(teacher))


def test_the_last_word_comes_first_and_the_order_follows_the_stored_times(db_client, sent):
    assert listed(db_client, sent)["last_word"] is None
    edit(db_client, sent, pickup_time="17:30")
    assert listed(db_client, sent)["last_word"] is None  # 첫 글은 칸을 고르며 쓴 글이라 고친 칸이 나중이에요
    say(db_client, sent)
    item = listed(db_client, sent)
    last, = [item["last_word"]]
    assert last["body"] == BUS and last["differs"] is None and last["edited_after"] == []
    assert item["field_edits"][0]["fields"] == ["pickup_time"] and item["field_edits"][0]["at"] < last["sent_at"]
    answer = told(db_client)
    assert answer.index(BUS) < answer.index("그 전에 고른 내용") < answer.index("17:30")


@pytest.mark.parametrize("value", [True, False])
def test_ai_reading_is_kept_for_that_version_only(db_client, sent, value):
    say(db_client, sent)
    before = row(sent)
    assert last_word.read(sent, Reader({"differs": value})) is value
    assert listed(db_client, sent)["last_word"]["differs"] is value
    assert (BUS in told(db_client)) is value
    after = row(sent)
    assert (after["care_detail"], after["title"], after["status"]) == (before["care_detail"], before["title"], before["status"])
    again = Reader({"differs": True})
    assert last_word.read(sent, again) is None and again.calls == 0  # 읽은 판은 다시 부르지 않아요
    decide(db_client, sent, "confirm")
    assert listed(db_client, sent)["last_word"]["differs"] is value  # 담임이 확인해도 글은 그대로 남아요
    say(db_client, sent, "[TEST] 회색 패딩 입고 가요")
    assert listed(db_client, sent)["last_word"]["differs"] is None


@pytest.mark.parametrize("answer", [{"differs": "true"}, {}, [], None])
def test_unread_words_stay_in_front(db_client, sent, answer):
    say(db_client, sent)
    assert last_word.read(sent, Reader(answer)) is None
    assert listed(db_client, sent)["last_word"]["differs"] is None and BUS in told(db_client)


def test_editing_a_field_after_the_words_keeps_them_and_asks_the_ai_again(db_client, sent):
    say(db_client, sent)
    last_word.read(sent, Reader({"differs": True}))
    care = edit(db_client, sent, pickup_name="[TEST] 하늘아빠")["care"]
    edit(db_client, sent, pickup_time="18:00")
    item = listed(db_client, sent)
    assert item["last_word"]["body"] == BUS and item["last_word"]["differs"] is None
    assert item["last_word"]["edited_after"] == ["pickup_name", "pickup_time"] and "last_word" not in care
    assert "지금 칸에 적힌 내용" in told(db_client)
    seen = []

    class Model(Reader):
        def json(self, system, user):
            seen.append(json.loads(user))
            return super().json(system, user)

    assert last_word.read(sent, Model({"differs": False})) is False
    assert seen[0]["fields_when_written"]["시간"] == "16:00" and seen[0]["fields_now"]["시간"] == "18:00"
    assert {c["field"]: (c["from"], c["to"]) for c in seen[0]["changed_after_text"]} == {
        "오는 분": ("[TEST] 김하늘아빠", "[TEST] 하늘아빠"), "시간": ("16:00", "18:00")}


def test_words_written_while_the_ai_was_reading_are_not_marked(db_client, sent):
    say(db_client, sent)

    class Slow(Reader):
        def json(self, system, user):
            say(db_client, sent, "[TEST] 아니에요, 할머니가 가요")
            return {"differs": False}

    assert last_word.read(sent, Slow({})) is None
    assert listed(db_client, sent)["last_word"]["body"] == "[TEST] 아니에요, 할머니가 가요"
    assert listed(db_client, sent)["last_word"]["differs"] is None


def test_the_server_path_starts_reading_after_words_and_after_an_edit(db_client, seeded_db, monkeypatch):
    """실제 서버는 요청 모듈을 backend.RequestActions로 감싸 불러요. 이어 쓴 때와 칸을 고친 때 모두 바로 읽기 시작해요."""
    from dataclasses import replace

    from app import backend
    from app.core import config, jobs
    from app.modules.orchestration import entry
    from app.modules.requests import runner

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.setattr(entry, "run_dispatch", lambda *_, **__: None)
    monkeypatch.setattr(jobs, "dispatch", lambda job, key, _: runner.run_request(key))
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    reader = Reader({"differs": True})
    person = Reader({"differs": False, "person": None})
    class Routed:
        def json(self, system, user):
            target = person if "selected_person" in json.loads(user) else reader
            return target.json(system, user)
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_, **__: Routed())
    rid = submit(db_client, "pickup", "[TEST] 아빠 · 16:00", pickup_name="[TEST] 아빠", pickup_time="16:00").json()["request"]["id"]
    assert reader.calls == 0 and person.calls == 1  # 접수 때도 고른 인계자를 대조해요
    say(db_client, rid)
    assert reader.calls == 1 and person.calls == 2 and listed(db_client, rid)["last_word"]["differs"] is True
    edit(db_client, rid, pickup_name="[TEST] 엄마")
    assert reader.calls == 2 and person.calls == 3 and listed(db_client, rid)["last_word"]["edited_after"] == ["pickup_name"]
