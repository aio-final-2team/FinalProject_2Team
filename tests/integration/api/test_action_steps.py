"""[TEST] 확인 카드가 부르는 기존 API: 한 번에 옮기기·두 번 눌러도 한 번·그사이 바뀌면 멈춤. mock·DB 같은 계약이에요."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_calendar import add, calendar_backend  # noqa: F401

EVENTS = f"{BASE}/calendar/events"


@pytest.fixture(autouse=True)
def step_backend(calendar_backend, monkeypatch):  # noqa: F811
    if calendar_backend == "db":
        from app.modules.consultations import busy_blocks
        from app.modules.daily_records import records as daily_records
        from app.modules.documents import staff_ask
    else:
        from app.mock import busy_blocks, daily_records, staff_ask
    monkeypatch.setattr(backend, "busy_blocks", busy_blocks)
    monkeypatch.setattr(backend, "daily_records", daily_records)
    monkeypatch.setattr(backend, "staff_ask", staff_ask)
    return calendar_backend


def new(client, who, mode, title="[TEST] 소방 훈련", date="2026-12-04", targets=(seed.CLASS_STAR,), **more):
    body = {"document_id": more.pop("document_id", None) or add(mode, "내용", targets=targets), "title": title, "date": date,
            "end_date": None, "closed": False} | more
    response = client.post(EVENTS, headers=who, json=body)
    assert response.status_code == 201, response.text
    return response.json(), body


def moved(event, body, **after):
    return body | after | {"replaces": {"event_id": event["event_id"], **{k: body[k] for k in ("date", "end_date", "closed")}}}


def shown(client, who):
    items = client.get(f"{BASE}/calendar", headers=who, params={"from": "2026-11-01", "to": "2027-02-28"}).json()["items"]
    return [(e["title"], e["date"], e["end_date"], e["closed"]) for e in items if e["confirmed"]]


def test_move_is_one_change_even_when_pressed_twice(client, teacher, step_backend):
    event, body = new(client, teacher, step_backend)
    step = moved(event, body, date="2026-12-17")
    first, second = (client.post(EVENTS, headers=teacher, json=step) for _ in range(2))
    assert first.status_code == second.status_code == 201 and first.json() == second.json()
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-17", None, False)]


def test_changing_only_the_end_keeps_the_event(client, teacher, step_backend):
    event, body = new(client, teacher, step_backend)
    step = moved(event, body, end_date="2026-12-05")
    for _ in range(2):
        assert client.post(EVENTS, headers=teacher, json=step).json()["event_id"] == event["event_id"]
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-04", "2026-12-05", False)]


def test_changed_meanwhile_stops_with_the_current_value(client, teacher, director, step_backend):
    event, body = new(client, teacher, step_backend)
    step = moved(event, body, date="2026-12-17")
    client.post(EVENTS, headers=teacher, json=body | {"end_date": "2026-12-06"})  # 다른 사람이 먼저 끝날을 고쳤어요
    response = client.post(EVENTS, headers=teacher, json=step)
    err(response, 409, "EVENT_CHANGED")
    assert response.json()["error"]["details"]["current"] == {
        "title": "[TEST] 소방 훈련", "date": "2026-12-04", "end_date": "2026-12-06", "closed": False}
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-04", "2026-12-06", False)]
    client.delete(f"{EVENTS}/{event['event_id']}", headers=director)  # 내리기는 원장님만 해요
    gone = client.post(EVENTS, headers=teacher, json=step)
    err(gone, 409, "EVENT_CHANGED")
    assert gone.json()["error"]["details"]["current"] is None and shown(client, teacher) == []


def test_move_does_not_overwrite_another_event_on_that_day(client, teacher, step_backend):
    event, body = new(client, teacher, step_backend, title="[TEST] 참관 수업")
    new(client, teacher, step_backend, title="[TEST] 참관 수업", date="2026-12-17", end_date="2026-12-18", document_id=body["document_id"])
    before = shown(client, teacher)
    err(client.post(EVENTS, headers=teacher, json=moved(event, body, date="2026-12-17")), 409, "EVENT_CHANGED")
    assert shown(client, teacher) == before and len(before) == 2


def test_move_cannot_touch_another_document_or_a_closed_day(client, teacher, director, step_backend):
    hidden = add(step_backend, "내용", targets=[seed.CLASS_SUN])
    other, other_body = new(client, director, step_backend, document_id=hidden)
    _, body = new(client, teacher, step_backend, title="[TEST] 견학")
    response = client.post(EVENTS, headers=teacher, json=moved(other, body, date="2026-12-20"))
    err(response, 409, "EVENT_CHANGED")
    assert response.json()["error"]["details"]["current"] is None  # 볼 수 없는 자료의 일정 값은 알려 주지 않아요
    closed, closed_body = new(client, director, step_backend, title="[TEST] 휴원", targets=(), closed=True)
    err(client.post(EVENTS, headers=teacher, json=moved(closed, closed_body, date="2026-12-21", closed=False)), 403, "FORBIDDEN_ROLE")
    assert len(shown(client, director)) == 3


def test_add_and_close_twice_leave_one_event(client, director, step_backend):
    event, body = new(client, director, step_backend, title="[TEST] 휴원", targets=())
    assert client.post(EVENTS, headers=director, json=body).json() == event
    step = moved(event, body, closed=True)
    assert [client.post(EVENTS, headers=director, json=step).status_code for _ in range(2)] == [201, 201]
    assert shown(client, director) == [("[TEST] 휴원", "2026-12-04", None, True)]


def test_remove_checks_the_value_the_card_showed(client, director, step_backend):
    event, body = new(client, director, step_backend, title="[TEST] 휴원", targets=(), closed=True)
    url = f"{EVENTS}/{event['event_id']}"
    err(client.delete(url, headers=director, params={"if_date": "2026-12-05", "if_closed": True}), 409, "EVENT_CHANGED")
    same = {"if_date": "2026-12-04", "if_closed": True}
    assert client.delete(url, headers=director, params=same).status_code == 204
    err(client.delete(url, headers=director, params=same), 404, "NOT_FOUND")


@pytest.mark.parametrize("what", ["record", "busy"])
def test_once_makes_one_row_and_without_it_nothing_changes(client, teacher, step_backend, what):
    if what == "record":
        url, listing = f"{BASE}/classrooms/{seed.CLASS_STAR}/records", {"date": "2030-01-07"}
        body = {"child_id": str(seed.CHILD), "body": "[TEST] 블록을 쌓았어요.", "note_date": "2030-01-07"}
        other = body | {"body": "[TEST] 그림을 그렸어요."}
    else:
        url, listing = f"{BASE}/staff/busy-blocks", {"from": "2030-01-07T00:00:00+09:00", "to": "2030-01-08T00:00:00+09:00"}
        body = {"start_at": "2030-01-07T17:00:00+09:00", "end_at": "2030-01-07T18:00:00+09:00", "kind": "meeting"}
        other = body | {"kind": "duty"}
    count = lambda: len(client.get(url, headers=teacher, params=listing).json()["items"])  # noqa: E731
    before = count()
    first, second = (client.post(url, headers=teacher, json=body | {"once": True}) for _ in range(2))
    assert first.status_code == second.status_code == 201 and first.json() == second.json() and "once" not in first.json()
    assert count() == before + 1
    client.post(url, headers=teacher, json=other | {"once": True})
    client.post(url, headers=teacher, json=body)
    assert count() == before + 3


def test_db_two_presses_at_the_same_time_and_a_broken_move(client, teacher, step_backend, monkeypatch):
    if step_backend != "db":
        pytest.skip("[TEST] 동시 실행과 되돌리기는 실제 DB에서만 봐요")
    event, body = new(client, teacher, step_backend)
    step = moved(event, body, date="2026-12-17")
    from app.modules.documents import calendar

    real = calendar.transaction

    class Broken:
        """새 날로 옮긴 뒤 남은 줄을 치우는 순간 끊긴 것처럼 만들어요."""
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if str(sql).strip().startswith("DELETE FROM org_events"):
                raise RuntimeError("[TEST] 끊김")
            return self.connection.execute(sql, *args)

    from contextlib import contextmanager

    @contextmanager
    def broken():
        with real() as connection:
            yield Broken(connection)

    with monkeypatch.context() as patch:
        patch.setattr(calendar, "transaction", broken)
        assert client.post(EVENTS, headers=teacher, json=step).status_code == 500
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-04", None, False)]

    record = {"child_id": str(seed.CHILD), "body": "[TEST] 동시에", "note_date": "2030-01-07", "once": True}
    busy = {"start_at": "2030-01-07T17:00:00+09:00", "end_at": "2030-01-07T18:00:00+09:00", "kind": "meeting", "once": True}
    with ThreadPoolExecutor(4) as pool:
        for url, value in ((EVENTS, step), (f"{BASE}/classrooms/{seed.CLASS_STAR}/records", record), (f"{BASE}/staff/busy-blocks", busy)):
            replies = list(pool.map(lambda _: client.post(url, headers=teacher, json=value), range(4)))
            assert [r.status_code for r in replies] == [201] * 4, [r.text for r in replies]
            assert len({r.text for r in replies}) == 1
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-17", None, False)]
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_records WHERE body='[TEST] 동시에'")) == 1


def test_asking_gives_a_card_and_pressing_it_uses_the_existing_api(client, teacher, step_backend, monkeypatch):
    """묻기 → 카드 → 기존 API까지 한 번에 봐요. AI는 가린 이름만 보고, 묻는 것만으로는 아무것도 안 바뀌어요."""
    new(client, teacher, step_backend)
    rounds, sent = [], []

    def reply(system, user):
        sent.append(user)
        token = re.search(r"⟪아이\d+⟫", json.loads(user)["question"])  # DB는 이름을 가려 보내고, 돌아온 자리표를 되돌려요
        return json.loads(json.dumps({"calls": rounds.pop(0), "done": False}).replace("CHILD", token[0] if token else "하늘"))

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_, **__: SimpleNamespace(json=reply))

    def ask(question, *calls):
        rounds[:] = [list(call) for call in calls]
        response = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": question})
        assert response.status_code == 200, response.text
        return response.json()["actions"]

    def press(card):
        for step in card["steps"]:
            response = client.request(step["method"], step["path"], headers=teacher, json=step["body"])
            assert response.status_code == 201, response.text

    [move] = ask("[TEST] 소방훈련이 17일로 바뀌었어요",
                 [{"tool": "events_to_change", "args": {}}],
                 [{"tool": "move_event", "args": {"refs": ["e1"], "date": "2026-12-17", "end_date": ""}}])
    assert json.loads(sent[1])["found"][0]["items"][0]["ref"] == "e1"
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-04", None, False)]
    press(move), press(move)
    assert shown(client, teacher) == [("[TEST] 소방 훈련", "2026-12-17", None, False)]

    sent.clear()
    [record] = ask("하늘이가 블록을 높이 쌓았어요 라고 남겨 주세요", [{"tool": "add_record", "args": {
        "operation": "create", "child": "CHILD", "body": "블록을 높이 쌓았어요", "date": "2030-01-07"}}])
    if step_backend == "db":
        assert "하늘" not in sent[0]
    press(record)
    items = client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/records", headers=teacher, params={"date": "2030-01-07"}).json()["items"]
    assert [(i["child_id"], i["body"]) for i in items] == [(str(seed.CHILD), "블록을 높이 쌓았어요")]


def test_mock_fixed_questions_show_cards_without_ai(client, teacher, step_backend, monkeypatch):
    if step_backend != "mock":
        pytest.skip("[TEST] 고정 문항은 mock에만 있어요")
    from app.mock.staff_ask import FIXED

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_, **__: pytest.fail("AI를 부르지 않아요"))
    kinds = [[card["kind"] for card in client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": q}).json()["actions"]]
             for q in FIXED]
    assert kinds == [["record_add"], ["busy_add"], [], []]
