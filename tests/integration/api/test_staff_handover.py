"""[TEST] 선생님을 반에서 빼면 그 반 글이 새 담임이나 '배정 전'으로 가는지 mock·임시 PG에서 함께 확인해요."""

from datetime import timedelta

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.conftest import _login
from tests.integration.api.helpers import BASE, decision, err
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_consultations import book, choose, prepare


@pytest.fixture(autouse=True, params=["mock", "db"])
def handover_backend(request, monkeypatch, _reset_store):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        request.getfixturevalue("ai_draft")
        from app.core import users
        from app.modules.accounts import onboarding
        from app.modules.cards import cards, card_views
        from app.modules.consultations import cancellation, video
        from app.modules.notifications import notifications
        from app.modules.requests import requests
    else:
        from app.mock import cards, card_views, notifications, onboarding, request_actions as requests
        from app.mock import consultation_cancellation as cancellation, consultation_video as video
        users = store
    for name, module in dict(users=users, cards=cards, card_views=card_views, onboarding=onboarding,
                             notifications=notifications, request_actions=requests, consultation_video=video,
                             consultation_cancellation=cancellation).items():
        monkeypatch.setattr(backend, name, module)
    return request.param


@pytest.fixture
def aide(client):
    return _login(client, "teacher03")


def put(client, director, teacher_id, room=seed.CLASS_STAR, homeroom=True):
    response = client.put(f"{BASE}/classrooms/{room}/staff/{teacher_id}", headers=director, json={"is_homeroom": homeroom})
    assert response.status_code == 200, response.text


def remove(client, director, teacher_id, room=seed.CLASS_STAR):
    response = client.delete(f"{BASE}/classrooms/{room}/staff/{teacher_id}", headers=director)
    assert response.status_code == 204, response.text


def swap(client, director, order="add_first"):
    steps = [lambda: put(client, director, seed.TEACHER_AIDE), lambda: remove(client, director, seed.TEACHER)]
    for step in steps if order == "add_first" else reversed(steps):
        step()


def reassign(client, director, cid, teacher_id):
    return client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                       json={"assignee_id": str(teacher_id), "reason": "[TEST] 부탁"})


def ids(client, headers, **params):
    response = client.get(BASE + "/cards", headers=headers, params={"size": 100, **params})
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["items"]}


def owner(client, director, cid):
    person = detail(client, director, cid)["card"]["assignee"]
    return person and person["id"]


def notified(client, headers, rid):
    # 밤에 돌려도 아침으로 미룬 알림까지 보게 해요.
    if backend.users is store:
        for row in store.state().notifications.values():
            row.deliver_after = min(row.deliver_after, store.now())
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE notifications SET deliver_after=least(deliver_after,now())"))
    items = client.get(BASE + "/notifications?size=100", headers=headers).json()["items"]
    return [row["kind"] for row in items if row["request_id"] == rid]


def blocked(client, headers, rid, cid):
    err(client.get(f"{BASE}/cards/{cid}", headers=headers), 404, "NOT_FOUND")
    err(client.get(f"{BASE}/requests/{rid}", headers=headers), 404, "NOT_FOUND")
    err(decision(client, headers, cid), 404, "NOT_FOUND")
    assert cid not in ids(client, headers) | ids(client, headers, filter="done")
    assert notified(client, headers, rid) == []


@pytest.mark.parametrize("order", ["add_first", "remove_first"])
def test_open_letter_reaches_the_new_homeroom(client, parent, teacher, director, aide, order):
    rid, cid = create(client, parent, teacher, type="inquiry")
    swap(client, director, order)
    blocked(client, teacher, rid, cid)
    current = detail(client, aide, cid)["card"]
    assert current["assignee"]["id"] == str(seed.TEACHER_AIDE) and current["my_turn"]
    assert cid in ids(client, aide, filter="needs_review")
    assert client.get(BASE + "/overview", headers=director).status_code == 200
    assert decision(client, aide, cid, version=current["version"]).status_code == 200


def test_open_letter_without_homeroom_waits_for_the_director(client, parent, teacher, director, aide):
    rid, cid = create(client, parent, teacher, type="inquiry")
    remove(client, director, seed.TEACHER)
    blocked(client, teacher, rid, cid)
    assert cid in ids(client, director, filter="unassigned") and owner(client, director, cid) is None
    # 새 담임을 반에 넣지 않고 원장이 반 밖 선생님에게 직접 맡겨도 돼요.
    assert reassign(client, director, cid, seed.TEACHER_AIDE).status_code == 200
    version = detail(client, aide, cid)["card"]["version"]
    assert decision(client, aide, cid, version=version).status_code == 200


@pytest.mark.parametrize("order", ["add_first", "remove_first"])
def test_letter_on_hold_keeps_its_date_and_follows_the_homeroom(client, parent, teacher, director, aide, order):
    rid, cid = create(client, parent, teacher, type="inquiry")
    until = (store.now().date() + timedelta(days=2)).isoformat()
    assert decision(client, teacher, cid, "hold", reason_text="[TEST] 확인 중", hold_until=until).status_code == 200
    if order == "remove_first":
        remove(client, director, seed.TEACHER)
        waiting = ids(client, director, filter="unassigned")
        assert cid in waiting and owner(client, director, cid) is None
        assert client.get(BASE + "/overview", headers=director).json()["unassigned"] == len(waiting)
        put(client, director, seed.TEACHER_AIDE)
    else:
        swap(client, director)
    blocked(client, teacher, rid, cid)
    current = detail(client, aide, cid)["card"]
    assert current["assignee"]["id"] == str(seed.TEACHER_AIDE) and current["status"] == "on_hold"
    assert cid in ids(client, aide, filter="on_hold")
    assert client.get(f"{BASE}/requests/{rid}", headers=aide).json()["request"]["hold_until"] == until
    assert decision(client, aide, cid, "resume", version=current["version"]).status_code == 200
    assert decision(client, aide, cid, version=current["version"] + 1).status_code == 200


def test_letter_given_to_a_teacher_outside_the_class_stays(client, parent, teacher, teacher_other, director):
    _, cid = create(client, parent, teacher, type="inquiry")
    assert reassign(client, director, cid, seed.TEACHER_OTHER).status_code == 200
    remove(client, director, seed.TEACHER_OTHER)  # 이 반에 없던 선생님이라 아무 일도 없어요
    swap(client, director)
    current = detail(client, teacher_other, cid)["card"]
    assert current["assignee"]["id"] == str(seed.TEACHER_OTHER)
    assert decision(client, teacher_other, cid, version=current["version"]).status_code == 200


@pytest.mark.parametrize("closed", [False, True])
def test_answered_letter_keeps_who_answered_and_the_parent_view(client, parent, teacher, director, aide, closed):
    rid, cid = create(client, parent, teacher)
    assert decision(client, teacher, cid).status_code == 200
    if closed:
        assert client.post(f"{BASE}/requests/{rid}/confirm", headers=parent).status_code == 200
        assert decision(client, teacher, cid, "complete", version=2).status_code == 200
    seen = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    before = detail(client, director, cid)
    row = next(r for f in ("done", "in_progress") for r in client.get(
        BASE + "/cards", headers=director, params={"size": 100, "filter": f}).json()["items"] if r["id"] == cid)
    swap(client, director)
    blocked(client, teacher, rid, cid)
    after = detail(client, aide, cid)
    acted, now = ([(e["action"], e["actor_id"]) for e in card["timeline"] if e["action"] != "permission_denied"]
                  for card in (before, after))
    assert ("approved", str(seed.TEACHER)) in acted
    assert now[:len(acted)] == acted
    assert after["messages"] == before["messages"]
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json() == seen
    if closed:
        assert now == acted and after["card"]["version"] == before["card"]["version"]
        moved = next(r for r in client.get(BASE + "/cards?size=100&filter=done", headers=aide).json()["items"] if r["id"] == cid)
        assert moved["finished_at"] == row["finished_at"]
        assert "reassigned" not in notified(client, aide, rid)


def test_answered_complaint_without_homeroom_can_be_given(client, parent, teacher, director, aide):
    rid, cid = create(client, parent, teacher)
    assert decision(client, teacher, cid).status_code == 200
    remove(client, director, seed.TEACHER)
    assert cid in ids(client, director, filter="unassigned")
    assert reassign(client, director, cid, seed.TEACHER_AIDE).status_code == 200
    assert client.post(f"{BASE}/requests/{rid}/confirm", headers=parent).status_code == 200
    version = detail(client, aide, cid)["card"]["version"]
    assert decision(client, aide, cid, "complete", version=version).status_code == 200


def test_letters_of_the_other_class_stay(client, parent, parent_other, teacher, teacher_other, director):
    _, star = create(client, parent, teacher, type="inquiry")
    response = client.post(BASE + "/requests", headers=parent_other, json={
        "client_request_id": "[TEST] sun", "child_id": str(seed.CHILD_OTHER), "type": "inquiry", "body": "[TEST] 햇님반 문의"})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    sun = next(r["id"] for r in client.get(BASE + "/cards?size=100", headers=teacher_other).json()["items"] if r["request_id"] == rid)
    put(client, director, seed.TEACHER, seed.CLASS_SUN)
    assert reassign(client, director, sun, seed.TEACHER).status_code == 200
    before = detail(client, teacher, sun)["card"]
    remove(client, director, seed.TEACHER)
    err(client.get(f"{BASE}/cards/{star}", headers=teacher), 404, "NOT_FOUND")
    assert detail(client, teacher, sun)["card"] == before
    assert notified(client, teacher, rid)


def test_assistant_in_and_out_moves_nothing_of_the_homeroom(client, parent, teacher, director, aide):
    _, cid = create(client, parent, teacher, type="inquiry")
    before = detail(client, teacher, cid)["card"]
    put(client, director, seed.TEACHER_AIDE, homeroom=False)
    assert detail(client, teacher, cid)["card"] == before
    remove(client, director, seed.TEACHER_AIDE)
    assert detail(client, teacher, cid)["card"] == before
    # 보조 선생님만 남으면 '배정 전'에 있다가 새 담임에게 가요.
    put(client, director, seed.TEACHER_AIDE, homeroom=False)
    remove(client, director, seed.TEACHER)
    assert owner(client, director, cid) is None
    put(client, director, seed.TEACHER_OTHER)
    assert owner(client, director, cid) == str(seed.TEACHER_OTHER)


@pytest.mark.parametrize("order", ["add_first", "remove_first"])
def test_chosen_consultation_time_moves_with_the_card(client, parent, teacher, director, aide, order):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    swap(client, director, order)
    blocked(client, teacher, rid, cid)
    current = detail(client, aide, cid)
    assert [c["slot_id"] for c in current["parent_choices"]] == [slots[0]["id"]]
    response = book(client, aide, cid, slots[0], version=current["card"]["version"])
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("way", ["add_first", "remove_first", "director"])
def test_booked_consultation_goes_to_the_new_teacher(client, parent, teacher, director, aide, way):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    booked = book(client, teacher, cid, slots[0])
    assert booked.status_code == 200, booked.text
    if way == "director":
        waiting = client.get(BASE + "/overview", headers=director).json()["unassigned"]
        remove(client, director, seed.TEACHER)
        left = ids(client, director, filter="unassigned")
        assert cid in left and client.get(BASE + "/overview", headers=director).json()["unassigned"] == len(left) > waiting
        assert reassign(client, director, cid, seed.TEACHER_AIDE).status_code == 200
        put(client, director, seed.TEACHER_AIDE)
    else:
        swap(client, director, way)
    blocked(client, teacher, rid, cid)
    url = f"{BASE}/consultations/{booked.json()['booking']['id']}/mode"
    err(client.patch(url, headers=teacher, json={"mode": "video"}), 403, "FORBIDDEN_ROLE")
    response = client.patch(url, headers=aide, json={"mode": "video"})
    assert response.status_code == 200, response.text


def test_medication_notice_moves(client, parent, teacher, director, aide):
    response = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": "[TEST] med", "child_id": str(seed.CHILD), "type": "medication", "body": "[TEST] 점심 뒤 감기약"})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    assert notified(client, teacher, rid) == ["care_requested"]
    notice = next(r for r in client.get(BASE + "/notifications?size=100", headers=teacher).json()["items"] if r["request_id"] == rid)
    swap(client, director)
    assert notified(client, teacher, rid) == [] and notified(client, aide, rid) == ["reassigned"]
    err(client.post(f"{BASE}/notifications/{notice['id']}/read", headers=teacher), 404, "NOT_FOUND")


def test_only_the_new_homeroom_hears_about_letters_left_to_do(client, parent, teacher, director, aide):
    todo, _ = create(client, parent, teacher, type="inquiry")
    answered, cid = create(client, parent, teacher, type="inquiry")
    assert decision(client, teacher, cid).status_code == 200
    put(client, director, seed.TEACHER_AIDE)
    for who in (teacher, aide):  # 새 담임을 넣기만 해서는 아무에게도 알리지 않아요
        notified(client, who, todo)
        items = client.get(BASE + "/notifications?size=100", headers=who).json()["items"]
        assert "reassigned" not in [row["kind"] for row in items]
    remove(client, director, seed.TEACHER)
    assert notified(client, aide, todo) == ["reassigned"] and notified(client, aide, answered) == []


def test_putting_the_teacher_back_undoes_the_removal(client, parent, teacher, director):
    """[TEST] 잘못 눌러 뺐다가 바로 다시 넣으면 안 끝난 글도 끝난 글도 처음과 같아요."""
    _, todo = create(client, parent, teacher, type="inquiry")
    rid, closed = create(client, parent, teacher)
    assert decision(client, teacher, closed).status_code == 200
    assert client.post(f"{BASE}/requests/{rid}/confirm", headers=parent).status_code == 200
    assert decision(client, teacher, closed, "complete", version=2).status_code == 200

    def inbox():
        rows = [row for f in (None, "done") for row in client.get(BASE + "/cards", headers=teacher, params={
            "size": 100, **({"filter": f} if f else {})}).json()["items"]]
        return {row["id"]: (row["status"], row["assignee"], row["finished_at"]) for row in rows}

    before = {cid: row for cid, row in inbox().items() if row[1]}  # 처음부터 담당이 없던 글은 돌아온 담임이 맡아요
    assert before[todo][1]["id"] == before[closed][1]["id"] == str(seed.TEACHER)
    remove(client, director, seed.TEACHER)
    assert owner(client, director, closed) is None
    put(client, director, seed.TEACHER)
    after = inbox()
    assert {cid: after[cid] for cid in before} == before
    assert "reassigned" not in notified(client, teacher, rid)
