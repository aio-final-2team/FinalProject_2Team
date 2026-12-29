"""[TEST] 모의 저장소와 격리 DB에서 같은 교직원 검토 계약을 확인한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import config, users
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import agent_reviews, seed, store
from app.modules.cards import commands as cards
from app.modules.orchestration import recovery, store as dispatch
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RoleResult, Scope, WorkItem
from app.modules.requests import commands
from db.seeds.consultations import seed_consultations
from tests.integration.api.helpers import BASE, err

URL = BASE + "/staff/reviews"
ORG = seed.ORG


@pytest.fixture(autouse=True, params=["mock", "db"])
def mode(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.modules.consents import consents
        directory = users
    else:
        from app.mock import consents
        directory = store
    monkeypatch.setattr(backend, "users", directory)
    monkeypatch.setattr(backend, "consents", consents)
    return request.param


def prepare(work="photo", kind="needs_info", hold=None, room=seed.CLASS_STAR, source=None):
    teacher = seed.TEACHER if room == seed.CLASS_STAR else seed.TEACHER_OTHER
    purpose = "human" if kind == "director_report" and work != "consult_prep" else work
    payload = {"summary": "[TEST] 요지", "evidence_ids": ["비공개"]}
    # 추가 확인의 글은 담당에게 보이는 까닭이고, 나머지 종류의 글은 초안이라 검토함에 보이지 않는다.
    payload["text"] = "[TEST] 확인할 내용" if kind == "needs_info" else "[TEST] 내부 원문"
    source_kind, sid = ("request", source) if source else (work, uuid4())
    if backend.users is store:
        assigned = seed.DIRECTOR if purpose == "human" else teacher
        return agent_reviews.add(ORG, room, assigned, kind, purpose, work, source_kind, sid, payload,
                                 {hold.value: {"reason": "[TEST] 보류"}} if hold else {})
    with transaction() as conn:
        now = datetime.now(KST)
        note = None
        if work == "consult_summary":
            seed_consultations(conn)
            note = sid = conn.scalar(text("""
                INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path,status,content,ai_original)
                SELECT org_id,id,teacher_id,'[TEST]','draft','{}','{}' FROM consultation_bookings
                WHERE id=:id RETURNING id
            """), dict(id=seed.demo_id("9b1")))
        if source:
            start = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL"), dict(id=sid))
        else:
            scope = Scope(ORG, room, teacher, now.date(), teacher)
            start = dispatch.enqueue(conn, ORG, Incident(ORG, sid, source_kind, sid, 1, None, scope, "[TEST]"))
        item = WorkItem(1, work)
        until = now + timedelta(minutes=1)
        key, = dispatch.register_items(conn, ORG, dispatch.claim(conn, ORG, start, until), (item,))
        result = RoleResult(item, holds=(Hold(hold, "[TEST] 보류"),) if hold else ())
        dispatch.complete(conn, ORG, dispatch.claim(conn, ORG, key, until), result)
        return cards.save_review(conn, ORG, key, CardDraft(kind, purpose, payload, consultation_note_id=note))


def decide(client, actor, rid, action="confirm", version=1, **extra):
    return client.post(f"{URL}/{rid}/decisions", headers=actor, json=dict(action=action, version=version, **extra))


def test_scope_and_version(client, teacher, teacher_other, parent):
    rid = prepare()
    err(client.get(URL, headers=parent), 403, "FORBIDDEN_ROLE")
    err(decide(client, parent, rid), 403, "FORBIDDEN_ROLE")
    err(decide(client, teacher_other, rid), 404, "NOT_FOUND")
    err(decide(client, teacher, rid, version=2), 409, "CARD_VERSION_CONFLICT")
    for action in ("send", "publish", "book", "approve"):
        err(decide(client, teacher, rid, action), 422, "VALIDATION_FAILED")
    err(decide(client, teacher, rid, confirmed_by=str(seed.TEACHER)), 422, "VALIDATION_FAILED")
    err(decide(client, teacher, rid, version=True), 422, "VALIDATION_FAILED")


def test_filter_before_page(client, teacher):
    first = prepare()
    prepare(room=seed.CLASS_SUN)
    second = prepare()
    prepare("consult_prep", "director_report")
    for page, rid in enumerate((second, first), 1):
        data = client.get(URL, headers=teacher, params=dict(kind="needs_info", size=1, page=page)).json()
        assert data["total"] == 2 and data["items"][0]["id"] == str(rid)
        assert set(data["items"][0]) == {"id", "version", "kind", "reason", "target", "allowed_actions", "child_name", "request_preview", "event_check", "reason_note", "confirm_resolves"}
    assert client.get(URL, headers=teacher, params=dict(classroom_id=str(seed.CLASS_SUN))).json()["total"] == 0


def test_private_and_director_views(client, teacher, director, teacher_other):
    private = prepare("consult_prep", "director_report")
    summary = prepare("consult_summary", "consult_summary")
    report = prepare("photo", "director_report")
    for actor in (teacher_other, director):
        err(decide(client, actor, private), 404, "NOT_FOUND")
        err(decide(client, actor, summary), 404, "NOT_FOUND")
    err(decide(client, teacher, report), 404, "NOT_FOUND")
    item, = client.get(URL, headers=director).json()["items"]
    assert item["id"] == str(report) and item["reason"] == "[TEST] 요지"
    assert "내부 원문" not in str(item) and "비공개" not in str(item)
    assert decide(client, teacher, private).status_code == 200
    own, = client.get(URL, headers=teacher).json()["items"]
    assert own["id"] == str(summary) and "내부 원문" not in str(own)
    assert decide(client, teacher, summary).status_code == 200
    if backend.users is users:
        with transaction() as conn:
            assert conn.scalar(text("SELECT status FROM consultation_notes WHERE id=:id"),
                               dict(id=own["target"]["consultation_note_id"])) == "draft"


def test_confirm_twice_keeps_h4_and_release_never_sends(client, teacher, mode):
    rid = prepare(hold=HoldCode.PHOTO_CONSENT)
    first = decide(client, teacher, rid)
    assert first.status_code == 200 and first.json()["version"] == 2
    assert decide(client, teacher, rid).json() == first.json()
    err(decide(client, teacher, rid, "recheck"), 409, "CARD_VERSION_CONFLICT")
    item, = client.get(URL, headers=teacher).json()["items"]
    assert item["hold_codes"] == ["H4"]
    assert item["version"] == 2 and "H4" in item["reason"] and item["allowed_actions"] == ["recheck"]
    assert "confirm_resolves" not in item
    if mode == "db":
        with transaction() as conn:
            hold = conn.scalar(text("SELECT id FROM agent_holds WHERE code='H4' AND released_at IS NULL"))
            assert hold
            dispatch.release_hold(conn, ORG, hold, seed.TEACHER)
            assert not conn.scalar(text("SELECT count(*) FROM events WHERE action IN ('sent','booked')"))
    else:
        store.state().agent_reviews[rid]["holds"].clear()
        assert not any(e.action in ("sent", "booked") for e in store.state().events)
    assert client.get(URL, headers=teacher).json()["total"] == 0


def test_recheck_once(client, teacher, mode):
    rid = prepare()
    first = decide(client, teacher, rid, "recheck")
    assert first.status_code == 200 and decide(client, teacher, rid, "recheck").json() == first.json()
    assert client.get(URL, headers=teacher).json()["items"][0]["allowed_actions"] == []
    if mode == "db":
        with transaction() as conn:
            key, = recovery.list_ready(conn, ORG)
            assert dispatch.get_dispatch(conn, ORG, key)["attempt"] == 2
            assert dispatch.claim(conn, ORG, key, datetime.now(KST) + timedelta(minutes=1)).attempt == 2


def request_source(mode, kind="inquiry"):
    args = dict(type=kind, child_id=seed.CHILD, client_request_id=str(uuid4()), body="[TEST] 상담도 해주세요",
                trace_id="[TEST]", previous_request_id=None)
    if mode == "mock":
        return store.create_request(store.get_user(seed.PARENT), **args)[0].id
    with transaction() as conn:
        return commands.intake(conn, users.get_user(seed.PARENT), design="a", **args)[0]["id"]


def test_consult_risk_releases_without_booking(client, teacher, mode):
    source = request_source(mode, "consultation")
    rid = prepare("consultation", "consult_slots", hold=HoldCode.RISK, source=source)
    assert decide(client, teacher, rid).status_code == 200
    if mode == "mock":
        assert not store.state().agent_reviews[rid]["holds"] and not store.confirmed_booking_of(source)
    else:
        with transaction() as conn:
            assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE code='H6'")) == seed.TEACHER
            assert not conn.scalar(text("SELECT id FROM consultation_bookings WHERE request_id=:id"), dict(id=source))
            assert len(commands.messages(conn, ORG, source)) == 1


def test_new_parent_input_keeps_followup(client, teacher, mode):
    source = request_source(mode)
    rid = prepare("consultation", "consult_slots", source=source)
    if mode == "mock":
        state = store.state()
        state.messages.append(store.Message(state.next_int(), source, "user", seed.PARENT, "[TEST] 변경"))
    else:
        with transaction() as conn:
            commands.append_message(conn, ORG, source, seed.PARENT, "[TEST] 변경")
    item, = client.get(URL, headers=teacher).json()["items"]
    assert item["id"] == str(rid) and "create_followup" in item["allowed_actions"]
    result = decide(client, teacher, rid, "create_followup")
    assert result.status_code == 200, result.text
    linked = UUID(result.json()["followup_request_id"])
    if mode == "mock":
        assert [m.body for m in store.messages_of(linked)] == ["[TEST] 상담도 해주세요"]
    else:
        with transaction() as conn:
            assert [m["body"] for m in commands.messages(conn, ORG, linked)] == ["[TEST] 상담도 해주세요"]


@pytest.mark.parametrize("mode", ["mock"], indirect=True)
@pytest.mark.parametrize("kind,work", [("inquiry", "consultation"), ("consultation", "inquiry")])
def test_mock_unclear_risk_goes_on_without_losing_the_original(client, teacher, mode, kind, work):
    source = request_source(mode, kind)
    rid = prepare(work, "consult_slots" if work == "consultation" else "reply_draft", hold=HoldCode.RISK, source=source)
    before, = client.get(URL, headers=teacher).json()["items"]
    assert ("create_followup" in before["allowed_actions"]) == (kind == "consultation")
    state = store.state()
    state.messages.append(store.Message(state.next_int(), source, "user", seed.PARENT, "[TEST] 새 글"))
    row, = client.get(URL, headers=teacher).json()["items"]
    assert "create_followup" in row["allowed_actions"]
    response = decide(client, teacher, rid, "create_followup")
    assert response.status_code == 200, response.text
    linked = UUID(response.json()["followup_request_id"])
    assert [m.body for m in store.messages_of(linked)] == ["[TEST] 상담도 해주세요"]
    assert not state.agent_reviews[rid]["holds"] and not store.confirmed_booking_of(source)
    assert decide(client, teacher, rid, "create_followup").json() == response.json()


def test_concurrent_followup_once(client, teacher, director, mode):
    source = request_source(mode)
    rid = prepare("consultation", "consult_slots", source=source)
    err(decide(client, director, rid, "create_followup"), 403, "FORBIDDEN_ROLE")
    assert "create_followup" in client.get(URL, headers=teacher).json()["items"][0]["allowed_actions"]
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: decide(client, teacher, rid, "create_followup"), range(2))
    assert a.status_code == 200 and a.json() == b.json()
    linked = UUID(a.json()["followup_request_id"])
    if mode == "mock":
        assert [r.id for r in store.state().requests.values() if r.client_request_id.startswith("followup:")] == [linked]
    else:
        with transaction() as conn:
            assert list(conn.scalars(text("SELECT id FROM requests WHERE client_request_id LIKE 'followup:%'"))) == [linked]
            assert len(commands.messages(conn, ORG, linked)) == 1
            assert commands.get_request(conn, ORG, linked)["type"] == "consultation"


@pytest.mark.parametrize("mode", ["mock"], indirect=True)
def test_mock_scope_notice_only_once_and_plain_notice_never_sends(client, director, mode, monkeypatch):
    # A의 권한 밖 안내는 즉시 한 번만 남고 원장 확인으로 다시 보내지 않는다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    args = dict(type="inquiry", child_id=seed.CHILD, previous_request_id=None, trace_id="[TEST]")
    parent = store.get_user(seed.PARENT)
    req, _ = store.create_request(parent, body="[TEST] 다른 가정의 민원 내용을 보여주세요.", client_request_id=str(uuid4()), **args)
    original, reply = store.messages_of(req.id)
    assert reply.sender_type == "agent" and reply.body.strip() and "[TEST]" not in reply.body
    item, = client.get(URL, headers=director).json()["items"]
    assert "H7" in item["reason"] and decide(client, director, item["id"]).status_code == 200
    assert req.status == "awaiting_review" and store.messages_of(req.id) == [original, reply]
    assert not any(e.action == "out_of_scope_answered" for e in store.events_of(req.id))
    monkeypatch.setattr(store, "_mock_proposal", lambda req: {"intent": "notice"})
    plain, _ = store.create_request(parent, body="[TEST] 단순 전달", client_request_id=str(uuid4()), **args)
    assert plain.status == "awaiting_review" and not store.cards_of(plain.id) and len(store.messages_of(plain.id)) == 1


def test_request_title_context_in_both_backends(client, teacher, mode):
    source = request_source(mode)
    prepare("consultation", "consult_slots", source=source)
    item, = client.get(URL, headers=teacher).json()["items"]
    assert item["child_name"] == store.state().children[seed.CHILD].display_name
    assert item["request_preview"] == "[TEST] 상담도 해주세요"
    assert item["event_check"] is None
