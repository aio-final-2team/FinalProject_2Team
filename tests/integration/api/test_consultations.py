"""T35의 시간 선택·담임 확정 계약을 모의·DB 두 모드에서 확인해요."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed, store
from app.mock.records import Note, Notification
from tests.integration.api.helpers import decision
from tests.integration.api.helpers import BASE, err, make_notifications_due
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_requests import notices


@pytest.fixture(autouse=True, params=["mock", "db"])
def consultation_backend(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.cards import cards, card_views
        from app.modules.requests import requests
        from app.modules.consultations import notes as consultation_notes
    else:
        from app.mock import cards, card_views, request_actions as requests
        from app.mock import consultation_notes
        users = store
    for name, module in dict(users=users, cards=cards, card_views=card_views, request_actions=requests,
                             consultation_notes=consultation_notes).items():
        monkeypatch.setattr(backend, name, module)
    return request.param


def prepare(client, parent, teacher):
    rid, cid = create(client, parent, teacher, type="consultation", body="[TEST] 친구 관계 상담")
    slots = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert len(slots) == 3
    return rid, cid, slots


def choose(client, parent, rid, slots):
    return client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent,
                       json={"slot_ids": [s["id"] for s in slots]})


def book(client, teacher, cid, slot, version=1):
    return client.post(f"{BASE}/cards/{cid}/bookings", headers=teacher,
                       json={"version": version, "slot_id": slot["id"]})


def test_choice_booking_permissions_version_events_and_parent_view(
    client, parent, parent_other, teacher, teacher_other, director
):
    rid, cid, slots = prepare(client, parent, teacher)
    err(choose(client, teacher, rid, slots[:1]), 403, "FORBIDDEN_ROLE")
    err(choose(client, parent_other, rid, slots[:1]), 404, "NOT_FOUND")
    err(book(client, teacher, cid, slots[0]), 409, "SLOT_NOT_CHOSEN")
    assert choose(client, parent, rid, slots[:2]).json()["request"]["status"] == "awaiting_review"
    selected = detail(client, teacher, cid)["parent_choices"]
    assert len(selected) == 2
    assert all(s["chosen_at"] < s["hold_expires_at"] for s in selected)
    err(choose(client, parent, rid, slots[:1]), 409, "INVALID_TRANSITION")
    err(book(client, parent, cid, slots[0]), 403, "FORBIDDEN_ROLE")
    err(book(client, director, cid, slots[0]), 403, "FORBIDDEN_ROLE")
    err(book(client, teacher_other, cid, slots[0]), 404, "NOT_FOUND")
    err(book(client, teacher, cid, slots[0], version=9), 409, "CARD_VERSION_CONFLICT")
    err(book(client, teacher, cid, slots[2]), 409, "SLOT_NOT_CHOSEN")
    response = book(client, teacher, cid, slots[0])
    assert response.status_code == 200, response.text
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert saved["request"]["status"] == "sent_or_booked"
    assert saved["request"]["status_label"] == "예약 확정"
    assert saved["consultation"]["booking"] == response.json()["booking"]
    assert len(saved["consultation"]["slots"]) == 1
    assert saved["consultation"]["slots"][0]["status"] == "confirmed"
    card = detail(client, teacher, cid)
    assert card["card"]["status"] == "done" and card["card"]["version"] == 2
    assert [e["action"] for e in card["timeline"]][-2:] == ["approved", "booked"]
    assert [(e["from_status"], e["to_status"]) for e in card["timeline"][-2:]] == [
        ("awaiting_review", "approved"), ("approved", "sent_or_booked")]
    err(book(client, teacher, cid, slots[0]), 409, "ALREADY_DECIDED")


def test_booking_notification_has_own_kind_title_and_local_date_time(client, parent, teacher, consultation_backend):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    response = book(client, teacher, cid, slots[0])
    assert response.status_code == 200, response.text
    saved = [n for n in notices(consultation_backend, rid) if n["kind"] == "consultation_booked"]
    assert len(saved) == 1
    notice = saved[0]
    assert (str(notice["recipient_id"]), str(notice["card_id"]), notice["title"]) == (
        str(seed.PARENT), cid, "상담 예약 확정")
    start, end = (datetime.fromisoformat(slots[0]["period"][key]) for key in ("start", "end"))
    assert notice["body"] == f"{start.month}월 {start.day}일 ({'월화수목금토일'[start.weekday()]}) {start:%H:%M}~{end:%H:%M} · 대면 상담"
    assert not any(n["kind"] == "sent_or_booked" for n in notices(consultation_backend, rid))
    err(book(client, teacher, cid, slots[0]), 409, "ALREADY_DECIDED")
    assert len([n for n in notices(consultation_backend, rid) if n["kind"] == "consultation_booked"]) == 1


def test_parent_notification_list_names_the_child_but_push_does_not(client, parent, teacher, consultation_backend, monkeypatch):
    """아이가 둘인 집은 어느 아이 소식인지 알아야 한다. 이름은 앱 안 목록에만 있고 잠금 화면에 뜨는 푸시 글에는 없다."""
    from app.modules.notifications import push
    if consultation_backend == "db":
        from app.modules.notifications import notifications
    else:
        from app.mock import notifications
    monkeypatch.setattr(backend, "notifications", notifications)
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert book(client, teacher, cid, slots[0]).status_code == 200
    items = client.get(f"{BASE}/notifications?size=100", headers=parent).json()["items"]
    booked = [n for n in items if n["kind"] == "consultation_booked" and n["request_id"] == rid]
    assert [n["child_name"] for n in booked] == ["하늘"]
    # 어느 글의 알림인지도 앱 안 목록에서 알 수 있어요(종류·보호자 글 첫 줄). 푸시는 그대로 고정 글이에요.
    assert [(n["request_type"], n["request_title"]) for n in booked] == [("consultation", "[TEST] 친구 관계 상담")]
    sent = push.message(booked[0]["id"], "consultation_booked", "consultation", "[TEST] token")["message"]["notification"]
    assert "하늘" not in sent["title"] + sent["body"] and sent["body"] == push.PUSH_BODY


def note_of_child(data_backend):
    """어제 별빛반에서 보낸 하늘이 알림장 하나를 만들어요."""
    note, batch, day = uuid4(), uuid4(), datetime.now(KST).date() - timedelta(days=1)
    if data_backend == "mock":
        store.state().notes[note] = Note(note, seed.ORG, batch, seed.CHILD, day, {"items": []}, status="sent")
        return note
    with transaction() as connection:
        room = connection.scalar(text("SELECT classroom_id FROM children WHERE id=:id"), {"id": seed.CHILD})
        connection.execute(text("INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,author_id)"
                                " VALUES (:id,:org,:room,:day,:teacher)"),
                           {"id": batch, "org": seed.ORG, "room": room, "day": day, "teacher": seed.TEACHER})
        connection.execute(text("INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,content)"
                                " VALUES (:id,:org,:batch,:child,:day,CAST(:content AS jsonb))"),
                           {"id": note, "org": seed.ORG, "batch": batch, "child": seed.CHILD, "day": day,
                            "content": '{"items": []}'})
    return note


def child_notice(data_backend, recipient, subject_type, subject_id):
    row = dict(org_id=seed.ORG, recipient_id=recipient, kind="note_sent", title="[TEST] 아이 소식",
               dedupe_key=f"[TEST] {uuid4()}", subject_type=subject_type, subject_id=subject_id)
    if data_backend == "mock":
        key, now = store.state().next_int(), store.now()
        store.state().notifications[key] = Notification(id=key, body=None, deliver_after=now, created_at=now, **row)
        return
    with transaction() as connection:
        connection.execute(text(f"INSERT INTO notifications({','.join(row)}) VALUES (:{',:'.join(row)})"), row)


def test_notification_hides_request_and_child_from_teacher_who_lost_them(
    client, parent, teacher, teacher_other, director, consultation_backend, monkeypatch
):
    """담임이 끝나고 카드도 넘긴 선생님은 요청을 열 수 없으니, 그 요청의 옛 알림은 목록에서 빠지고 아이 소식에는 이름이 안 보여요."""
    if consultation_backend == "db":
        from app.modules.notifications import notifications
    else:
        from app.mock import notifications
    monkeypatch.setattr(backend, "notifications", notifications)
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert decision(client, teacher, cid, "escalate").status_code == 200  # 원장에게도 알림이 가요

    def shown(headers):
        make_notifications_due(consultation_backend, rid)
        items = client.get(f"{BASE}/notifications?size=100", headers=headers).json()["items"]
        return {(n["child_name"], n["request_type"], n["request_title"]) for n in items if n["request_id"] == rid}

    def about_child(headers):
        """요청 없이 아이에만 매인 알림(반 사진·알림장)의 아이 이름이에요."""
        items = client.get(f"{BASE}/notifications?size=100", headers=headers).json()["items"]
        return [n["child_name"] for n in items if n["title"] == "[TEST] 아이 소식"]

    about = [("child", seed.CHILD), ("daily_note", note_of_child(consultation_backend))]
    for who in (seed.TEACHER, seed.DIRECTOR, seed.PARENT):
        for kind, subject in about:
            child_notice(consultation_backend, who, kind, subject)
    title = {("하늘", "consultation", "[TEST] 친구 관계 상담")}
    assert about_child(teacher) == ["하늘"] * 2
    assert shown(teacher) == title
    assert client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                       json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 인계"}).status_code == 200
    assert shown(teacher) == title  # 카드를 넘겨도 아직 담임이면 요청을 열 수 있어요
    yesterday = datetime.now(KST).date() - timedelta(days=1)
    if consultation_backend == "db":
        with transaction() as connection:
            connection.execute(text("UPDATE classroom_staff SET valid_to=:day WHERE user_id=:id"),
                               {"day": yesterday, "id": seed.TEACHER})
    else:
        for staff in store.state().classroom_staff:
            if staff.user_id == seed.TEACHER:
                staff.valid_to = yesterday
    err(client.get(f"{BASE}/requests/{rid}", headers=teacher), 404, "NOT_FOUND")
    assert shown(teacher) == set() and about_child(teacher) == [None] * 2
    assert shown(teacher_other) == shown(director) == shown(parent) == title
    assert about_child(director) == about_child(parent) == ["하늘"] * 2


@pytest.mark.parametrize("candidate_status", ["none", "discarded", "proposed", "chosen_by_parent"])
def test_reassign_consultation_reproposes_only_when_no_live_candidates(
    client, parent, teacher, director, consultation_backend, candidate_status
):
    rid, cid, slots = prepare(client, parent, teacher)
    if candidate_status == "chosen_by_parent":
        assert choose(client, parent, rid, slots).status_code == 200
    elif candidate_status != "proposed":
        if consultation_backend == "mock":
            for slot in slots:
                if candidate_status == "none":
                    del store.state().slots[slot["id"]]
                else:
                    store.state().slots[slot["id"]].status = "discarded"
        else:
            with transaction() as connection:
                statement = ("DELETE FROM consultation_slots WHERE card_id=:id" if candidate_status == "none"
                             else "UPDATE consultation_slots SET status='discarded' WHERE card_id=:id")
                connection.execute(text(statement), {"id": cid})
    before = notices(consultation_backend, rid)
    response = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                           json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 담당자 변경"})
    assert response.status_code == 200, response.text
    assert response.json()["card"]["version"] == 2
    new = [n for n in notices(consultation_backend, rid) if n["id"] not in {n["id"] for n in before}]
    reassigned = [n for n in new if n["kind"] == "reassigned"]
    assert len(reassigned) == 1
    assert str(reassigned[0]["recipient_id"]) == str(seed.TEACHER_OTHER)
    assert reassigned[0]["title"] == "요청이 배정됐어요"
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    needs_candidates = candidate_status in ("none", "discarded")
    assert saved["request"]["status"] == ("awaiting_review" if candidate_status == "chosen_by_parent" else "needs_info")
    candidates = saved["consultation"]["slots"]
    assert len(candidates) == 3
    assert {s["id"] for s in slots}.isdisjoint(s["id"] for s in candidates) == needs_candidates
    parent_notices = [n for n in new if str(n["recipient_id"]) == str(seed.PARENT)]
    assert [n["kind"] for n in parent_notices] == (["needs_info"] if needs_candidates else [])
    if consultation_backend == "mock":
        teachers = {store.state().slots[s["id"]].teacher_id for s in candidates}
    else:
        with transaction() as connection:
            teachers = set(connection.scalars(text("SELECT teacher_id FROM consultation_slots WHERE id=ANY(:ids)"),
                                               {"ids": [s["id"] for s in candidates]}))
    assert teachers == {seed.TEACHER_OTHER}
    if not needs_candidates:
        assert candidates == slots if candidate_status == "proposed" else all(
            s["status"] == "chosen_by_parent" for s in candidates)


@pytest.mark.parametrize("chosen", [False, True])
@pytest.mark.parametrize("conflict", ["busy", "booking", "delayed", "adjacent", "unavailable"])
def test_reassign_rechecks_conflicts_refills_only_missing_and_resets_lost_choices(
    client, parent, teacher, teacher_other, director, consultation_backend, chosen, conflict
):
    from types import SimpleNamespace
    from app.core.db import get_engine
    from tests.integration.api.test_consultation_reminders import booking

    rid, cid, slots = prepare(client, parent, teacher)
    if chosen:
        assert choose(client, parent, rid, slots[:2]).status_code == 200
    start, end = (datetime.fromisoformat(slots[0]["period"][key]) for key in ("start", "end"))
    engine = get_engine() if consultation_backend == "db" else None
    if conflict in ("booking", "delayed"):
        bid, _ = booking(SimpleNamespace(engine=engine), start if conflict == "booking" else start-timedelta(minutes=30),
                         teacher=seed.TEACHER_OTHER)
        if conflict == "delayed":
            if engine:
                with engine.begin() as connection:
                    connection.execute(text("UPDATE consultation_bookings SET expected_end_at=:end WHERE id=:id"),
                                       {"id": bid, "end": end})
            else:
                store.state().bookings[bid].expected_end_at = end
    else:
        if conflict == "adjacent":
            start, end = start-timedelta(minutes=30), start
        elif conflict == "unavailable":
            end = start+timedelta(days=15)
        if engine:
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO staff_busy_blocks (org_id,user_id,period,kind)
                    VALUES (:org,:teacher,tstzrange(:start,:end,'[)'),'meeting')
                """), {"org": seed.ORG, "teacher": seed.TEACHER_OTHER, "start": start, "end": end})
        else:
            store.state().staff_busy_blocks.append({"org_id": seed.ORG, "user_id": seed.TEACHER_OTHER,
                                                   "period": {"start": start, "end": end}})
    before = {n["id"] for n in notices(consultation_backend, rid)}
    response = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                           json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 일정 재검사"})
    assert response.status_code == 200, response.text
    assert response.json()["card"]["version"] == 2
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    candidates = saved["consultation"]["slots"]
    discarded = slots if conflict == "unavailable" else slots[:1] if conflict != "adjacent" else []
    kept = [s for s in slots if s not in discarded]
    assert len(candidates) == (0 if conflict == "unavailable" else 3)
    assert {s["id"] for s in kept} <= {s["id"] for s in candidates}
    assert {s["id"] for s in discarded}.isdisjoint(s["id"] for s in candidates)
    if engine:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id,status,teacher_id,round,chosen_at FROM consultation_slots WHERE card_id=:id"),
                                      {"id": cid}).mappings().all()
    else:
        rows = [s.__dict__ for s in store.slots_of_request(UUID(rid))]
    assert {r["id"] for r in rows if r["status"] == "discarded"} == {s["id"] for s in discarded}
    assert all(r["teacher_id"] == seed.TEACHER_OTHER for r in rows if r["status"] != "discarded")
    assert len([r for r in rows if r["round"] == 2]) == (1 if conflict not in ("adjacent", "unavailable") else 0)
    reset = chosen and bool(discarded)
    assert saved["request"]["status"] == ("awaiting_review" if chosen and not reset else "needs_info")
    parent_notices = [n["kind"] for n in notices(consultation_backend, rid)
                      if n["id"] not in before and str(n["recipient_id"]) == str(seed.PARENT)]
    assert parent_notices == (["needs_info"] if reset else [])
    if reset:
        assert all(r["status"] == "proposed" and r["chosen_at"] is None for r in rows if r["status"] != "discarded")
        if candidates:
            assert choose(client, parent, rid, candidates[-1:]).status_code == 200
            assert book(client, teacher_other, cid, candidates[-1], version=2).status_code == 200


def test_other_request_and_discarded_round_candidates_are_not_selectable(client, parent, teacher):
    rid, cid, slots = prepare(client, parent, teacher)
    other_rid, _, others = prepare(client, parent, teacher)
    err(choose(client, parent, rid, others[:1]), 404, "NOT_FOUND")
    response = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent,
                           json={"none_fit": True, "preferred_times": "[TEST] 다른 시간"})
    assert response.status_code == 200 and response.json()["request"]["status"] == "needs_info"
    after = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert len(after) == 3 and not ({s["id"] for s in slots} & {s["id"] for s in after})
    assert after[0]["period"]["start"] > slots[0]["period"]["start"]
    err(choose(client, parent, rid, slots[:1]), 404, "NOT_FOUND")
    assert choose(client, parent, rid, after[:1]).status_code == 200
    assert choose(client, parent, other_rid, others[:1]).status_code == 200
    err(book(client, teacher, cid, others[0]), 404, "NOT_FOUND")
    assert book(client, teacher, cid, after[0]).status_code == 200


@pytest.mark.parametrize("reassign", [False, True])
def test_colliding_booking_discards_only_conflict_and_reproposes_for_parent(
    client, parent, teacher, teacher_other, director, consultation_backend, reassign
):
    pairs = [prepare(client, parent, teacher) for _ in range(2)]
    for index, (rid, _, slots) in enumerate(pairs):
        assert choose(client, parent, rid, slots[index:] if index else slots[:1]).status_code == 200
    # 예전 체크가 겹친 경우도 최종 확정에서 지키도록 선택 후 겹침을 만들어요.
    set_period(pairs[1][2][1], pairs[0][2][0]["period"], consultation_backend)
    assert pairs[0][2][0]["period"] == pairs[1][2][0]["period"]
    assert book(client, teacher, pairs[0][1], pairs[0][2][0]).status_code == 200
    rid, cid, slots = pairs[1]
    before = notices(consultation_backend, rid)
    err(book(client, teacher, cid, slots[1]), 409, "SLOT_TAKEN")
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert saved["request"]["status"] == "needs_info"
    assert saved["consultation"]["booking"] is None
    after = saved["consultation"]["slots"]
    assert slots[1]["id"] not in {s["id"] for s in after}
    # 첫 후보도 방금 확정된 시각과 같아졌으므로 화면에서는 숨겨요. 선택한 비충돌 후보는 남아요.
    assert slots[0]["id"] not in {s["id"] for s in after}
    assert slots[2]["id"] in {s["id"] for s in after}
    assert next(s for s in after if s["id"] == slots[2]["id"])["status"] == "chosen_by_parent"
    new_slots = [s for s in after if s["id"] not in {s["id"] for s in slots}]
    assert len(new_slots) == 3
    assert all(s["period"]["start"] >= pairs[0][2][0]["period"]["end"] for s in new_slots)
    timeline = detail(client, teacher, cid)["timeline"]
    event = next(e for e in timeline if e["action"] == "slot_conflict_reproposed")
    assert event["detail"]["slot_id"] == slots[1]["id"]
    assert set(event["detail"]["new_slot_ids"]) == {s["id"] for s in new_slots}
    assert not any(e["action"] in ("approved", "booked") for e in timeline)
    new = [n for n in notices(consultation_backend, rid) if n["id"] not in {n["id"] for n in before}]
    assert [(n["kind"], str(n["recipient_id"])) for n in new] == [("needs_info", str(seed.PARENT))]
    if reassign:
        start = min(datetime.fromisoformat(s["period"]["start"]) for s in after)
        end = max(datetime.fromisoformat(s["period"]["end"]) for s in after)
        if consultation_backend == "mock":
            store.state().staff_busy_blocks.append({"org_id": seed.ORG, "user_id": seed.TEACHER_OTHER,
                                                   "period": {"start": start, "end": end}})
        else:
            with transaction() as connection:
                connection.execute(text("""
                    INSERT INTO staff_busy_blocks (org_id,user_id,period,kind)
                    VALUES (:org,:teacher,tstzrange(:start,:end,'[)'),'meeting')
                """), {"org": seed.ORG, "teacher": seed.TEACHER_OTHER, "start": start, "end": end})
        response = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                               json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 여러 회차 재검사"})
        assert response.status_code == 200, response.text
        replacements = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
        # 조회에서 숨긴 옛 후보도 재배정 때에는 새 교사 후보로 교체해요.
        assert len(replacements) == 5 and len(after) == 4
        assert {s["id"] for s in after}.isdisjoint(s["id"] for s in replacements)
        assert all(datetime.fromisoformat(s["period"]["start"]) >= end for s in replacements)
        assert choose(client, parent, rid, replacements[:1]).status_code == 200
        assert book(client, teacher_other, cid, replacements[0], version=3).status_code == 200
        return
    assert choose(client, parent, rid, [slots[2]]).status_code == 200
    assert book(client, teacher, cid, slots[2], version=2).status_code == 200


def test_simultaneous_confirmations_of_same_card_only_record_once(
    client, parent, teacher, consultation_backend, monkeypatch
):
    from app.mock import cards as mock_cards
    from app.modules.cards import cards as db_cards

    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    cards = mock_cards if consultation_backend == "mock" else db_cards
    original = cards.version
    entered, release, second_started = Event(), Event(), Event()

    def pause(*args, **kwargs):
        original(*args, **kwargs)
        entered.set()
        assert release.wait(10)

    def second():
        second_started.set()
        return book(client, teacher, cid, slots[0])

    monkeypatch.setattr(cards, "version", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(book, client, teacher, cid, slots[0])
        try:
            assert entered.wait(10)
            other = pool.submit(second)
            assert second_started.wait(5)
            with pytest.raises(TimeoutError):
                other.result(timeout=0.5)
        finally:
            release.set()
        responses = [first.result(timeout=10), other.result(timeout=10)]
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert next(r for r in responses if r.status_code == 409).json()["error"]["code"] == "ALREADY_DECIDED"
    events = detail(client, teacher, cid)["timeline"]
    assert len([e for e in events if e["action"] == "booked"]) == 1


def test_expired_choice_is_released_once_and_can_be_selected_again(client, parent, teacher, consultation_backend):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    if consultation_backend == "mock":
        store.state().slots[slots[0]["id"]].chosen_at = store.now() - timedelta(hours=25)
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '25 hours' WHERE id=:id"),
                               {"id": slots[0]["id"]})
    err(book(client, teacher, cid, slots[0]), 409, "SLOT_NOT_CHOSEN")
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["status"] == "needs_info"
    for _ in range(2):
        data = detail(client, teacher, cid)
        assert data["parent_choices"] == []
        assert len([e for e in data["timeline"] if e["action"] == "slot_hold_expired"]) == 1
    if consultation_backend == "mock":
        notifications = [n for n in store.state().notifications.values()
                         if n.request_id == UUID(rid) and n.kind == "slot_hold_expired"]
        assert len(notifications) == 1
    else:
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id AND kind='slot_hold_expired'"),
                                     {"id": rid}) == 1
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert book(client, teacher, cid, slots[0]).status_code == 200


def test_rejected_consultation_has_new_candidates_and_needs_parent_choice(client, parent, teacher):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    response = client.post(f"{BASE}/cards/{cid}/decisions", headers=teacher,
                           json={"version": 1, "decision": "reject", "reason_code": "slot_unavailable"})
    assert response.status_code == 200, response.text
    next_card = response.json()["next_card_id"]
    assert next_card and next_card != cid
    current = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert current["request"]["status"] == "needs_info"
    after = current["consultation"]["slots"]
    assert len(after) == 3 and all(s["status"] == "proposed" for s in after)
    err(choose(client, parent, rid, slots[:1]), 404, "NOT_FOUND")
    assert choose(client, parent, rid, after[:1]).status_code == 200
    assert book(client, teacher, next_card, after[0]).status_code == 200


def test_reassigned_teacher_from_other_class_can_confirm_as_card_assignee(client, parent, teacher, teacher_other, director):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    response = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                           json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 재배정"})
    assert response.status_code == 200, response.text
    assert client.get(f"{BASE}/cards/{cid}", headers=teacher_other).status_code == 200
    err(book(client, teacher, cid, slots[0], version=2), 403, "FORBIDDEN_ROLE")
    assert book(client, teacher_other, cid, slots[0], version=2).status_code == 200


def set_period(slot, period, mode):
    values = {key: datetime.fromisoformat(value) if isinstance(value, str) else value for key, value in period.items()}
    if mode == "mock":
        store.state().slots[slot["id"]].period = values
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE consultation_slots SET period=tstzrange(:start,:end,'[)') WHERE id=:id"),
                               {"id": slot["id"], **values})


def age_choice(slot, mode):
    if mode == "mock":
        store.state().slots[slot["id"]].chosen_at = store.now()-timedelta(hours=25)
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '25 hours' WHERE id=:id"),
                               {"id": slot["id"]})


@pytest.mark.parametrize("stage", ["check", "book"])
def test_started_candidate_is_rejected_without_state_change(client, parent, teacher, consultation_backend, stage):
    rid, cid, slots = prepare(client, parent, teacher)
    if stage == "book":
        assert choose(client, parent, rid, slots[:1]).status_code == 200
    start = store.now()-timedelta(hours=1)
    set_period(slots[0], {"start": start, "end": start+timedelta(minutes=30)}, consultation_backend)
    before = detail(client, teacher, cid)
    response = choose(client, parent, rid, slots[:1]) if stage == "check" else book(client, teacher, cid, slots[0])
    err(response, 409, "SLOT_PAST")
    assert detail(client, teacher, cid) == before
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["booking"] is None


@pytest.mark.parametrize("automatic", [False, True])
def test_hold_keeps_expired_choice_until_resume_then_parent_can_choose(
    client, parent, teacher, consultation_backend, automatic
):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    until = (store.now().date()+timedelta(days=3)).isoformat()
    assert decision(client, teacher, cid, "hold", hold_until=until, reason_text="[TEST] 확인 중").status_code == 200
    age_choice(slots[0], consultation_backend)
    for _ in range(2):
        saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
        assert saved["request"]["status"] == "on_hold"
        assert saved["consultation"]["slots"][0]["status"] == "chosen_by_parent"
    err(choose(client, parent, rid, slots[:1]), 409, "INVALID_TRANSITION")
    if automatic:
        if consultation_backend == "mock":
            store.state().cards[UUID(cid)].hold_until = store.now().date()
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), {"id": cid})
        version = 3
    else:
        resumed = decision(client, teacher, cid, "resume", version=2)
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["request"]["status"] == "needs_info"
        version = 3
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["status"] == "needs_info"
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert book(client, teacher, cid, slots[0], version=version).status_code == 200
    assert len([e for e in detail(client, teacher, cid)["timeline"] if e["action"] == "slot_hold_expired"]) == 1


@pytest.mark.parametrize("expired", [False, True])
def test_consultation_escalation_requires_instruction_and_closes_report(
    client, parent, teacher, director, consultation_backend, expired
):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    waiting = client.get(f"{BASE}/overview", headers=director).json()["waiting"]
    escalated = decision(client, teacher, cid, "escalate")
    assert escalated.status_code == 200, escalated.text
    report_id = escalated.json()["next_card_id"]
    assert client.get(f"{BASE}/overview", headers=director).json()["waiting"] == waiting+1
    if expired:
        age_choice(slots[0], consultation_backend)
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert saved["request"]["status"] == "escalated"
    assert saved["consultation"]["slots"][0]["status"] == "chosen_by_parent"
    err(book(client, teacher, cid, slots[0], version=2), 409, "INVALID_TRANSITION")
    assert detail(client, director, report_id)["card"]["status"] == "pending"
    # 담임이 올린 보고는 확인만으로 닫지 못해요. 닫히면 요청이 escalated에서 풀 길이 없어요.
    err(decision(client, director, report_id, "acknowledge"), 409, "INVALID_TRANSITION")
    assert detail(client, director, report_id)["card"]["status"] == "pending"
    response = client.post(f"{BASE}/cards/{report_id}/instructions", headers=director,
                           json={"version": 1, "instruction": "[TEST] 상담을 진행해 주세요"})
    assert response.status_code == 200, response.text
    assert response.json()["card"]["status"] == "done"
    assert client.get(f"{BASE}/overview", headers=director).json()["waiting"] == waiting
    if expired:
        assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["status"] == "needs_info"
        assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert book(client, teacher, cid, slots[0], version=2).status_code == 200
    err(client.post(f"{BASE}/cards/{report_id}/instructions", headers=director,
                    json={"version": 1, "instruction": "[TEST] 중복 지시"}), 409, "ALREADY_DECIDED")
    assert len([e for e in detail(client, teacher, cid)["timeline"] if e["action"] == "booked"]) == 1


@pytest.mark.parametrize("confirmed", [False, True])
def test_choice_rejects_other_live_hold_or_confirmed_booking_atomically(
    client, parent, teacher, consultation_backend, confirmed
):
    first, second = [prepare(client, parent, teacher) for _ in range(2)]
    # 두 번 생성하는 사이 날짜가 바뀌어도 충돌 상황은 같게 맞춰요.
    for candidate, original in zip(second[2], first[2], strict=True):
        set_period(candidate, original["period"], consultation_backend)
    assert choose(client, parent, first[0], first[2][:1]).status_code == 200
    if confirmed:
        assert book(client, teacher, first[1], first[2][0]).status_code == 200
    # 자유 후보와 겹치는 후보를 함께 보내도 부분 체크하지 않아요.
    before = detail(client, teacher, second[1])
    err(choose(client, parent, second[0], second[2][:2]), 409, "SLOT_TAKEN")
    assert detail(client, teacher, second[1]) == before
    assert choose(client, parent, second[0], second[2][1:2]).status_code == 200


def test_booking_checks_version_and_candidate_before_nonconsultation_kind(client, parent, teacher):
    _, cid = create(client, parent, teacher, type="inquiry", body="[TEST] 문의")
    err(book(client, teacher, cid, {"id": 9223372036854775807}, version=9), 409, "CARD_VERSION_CONFLICT")
    err(book(client, teacher, cid, {"id": 9223372036854775807}), 404, "NOT_FOUND")


@pytest.mark.parametrize("confirmed", [False, True])
def test_new_candidates_skip_live_checks_and_confirmed_bookings(client, parent, teacher, confirmed):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:2]).status_code == 200
    if confirmed:
        assert book(client, teacher, cid, slots[0]).status_code == 200
    _, new_cid, candidates = prepare(client, parent, teacher)
    busy = slots[:1] if confirmed else slots[:2]
    for candidate in candidates:
        for taken in busy:
            assert candidate["period"]["start"] >= taken["period"]["end"] or taken["period"]["start"] >= candidate["period"]["end"]
    # 제안부터 빈 칸을 주므로 이어지는 보호자 체크도 성공해요.
    new_rid = detail(client, teacher, new_cid)["request"]["id"]
    assert choose(client, parent, new_rid, candidates[:1]).status_code == 200


@pytest.mark.parametrize("stage", ["choice", "booking"])
def test_previously_issued_candidate_rejects_new_delay_overlap(
    client, parent, teacher, consultation_backend, stage
):
    from types import SimpleNamespace
    from app.core.db import get_engine
    from tests.integration.api.test_consultation_reminders import booking
    rid, cid, offered = prepare(client, parent, teacher)
    slot = offered[0]
    if stage == "booking":
        assert choose(client, parent, rid, [slot]).status_code == 200
    start = datetime.fromisoformat(slot["period"]["start"])
    engine = get_engine() if consultation_backend == "db" else None
    bid, _ = booking(SimpleNamespace(engine=engine), start-timedelta(minutes=30))
    until = start+timedelta(minutes=20)
    if engine:
        with engine.begin() as c:
            c.execute(text("UPDATE consultation_bookings SET expected_end_at=:until WHERE id=:id"),
                      {"id": bid, "until": until})
    else:
        store.state().bookings[bid].expected_end_at = until
    response = choose(client, parent, rid, [slot]) if stage == "choice" else book(client, teacher, cid, slot)
    err(response, 409, "SLOT_TAKEN")
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["booking"] is None


def test_none_fit_prefers_requested_window_and_notifies_teacher(client, parent, teacher, consultation_backend):
    rid, cid, slots = prepare(client, parent, teacher)
    day = store.now().date()+timedelta(days=7)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    preferred = f"[TEST] {day} 오후 4시~5시"
    before = notices(consultation_backend, rid)
    response = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent,
                           json={"none_fit": True, "preferred_times": preferred})
    assert response.status_code == 200, response.text
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    after = saved["consultation"]["slots"]
    first = datetime.fromisoformat(after[0]["period"]["start"])
    assert first.date() == day and first.hour == 16
    assert set(s["id"] for s in slots).isdisjoint(s["id"] for s in after)
    assert saved["request"]["status"] == "needs_info"
    new = [n for n in notices(consultation_backend, rid) if n["id"] not in {n["id"] for n in before}]
    assert len(new) == 1
    assert (new[0]["kind"], str(new[0]["recipient_id"]), str(new[0]["card_id"]), new[0]["body"]) == (
        "parent_message", str(seed.TEACHER), cid, preferred)
    event = detail(client, teacher, cid)["timeline"][-1]
    assert event["detail"]["preferred_times"] == preferred


@pytest.mark.parametrize("phase", ["needs_info", "awaiting_review"])
@pytest.mark.parametrize("finish", ["acknowledge", "resume", "automatic"])
def test_consultation_report_decisions_do_not_change_parent_flow(
    client, parent, teacher, director, consultation_backend, phase, finish
):
    rid, cid = create(client, parent, teacher, type="consultation", body="[TEST] 아이가 다쳤어요 상담")
    slots = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    report_id = next(row["id"] for row in client.get(BASE+"/cards?size=100", headers=director).json()["items"]
                     if row["request_id"] == rid and row["kind"] == "director_report")
    if phase == "awaiting_review":
        assert choose(client, parent, rid, slots[:1]).status_code == 200
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    parent_notices = [n for n in notices(consultation_backend, rid) if str(n["recipient_id"]) == str(seed.PARENT)]
    err(decision(client, teacher, report_id, "acknowledge"), 403, "FORBIDDEN_ROLE")
    held = decision(client, director, report_id, "hold", reason_text="[TEST] 보고 확인 예정",
                    hold_until=(store.now().date()+timedelta(days=3)).isoformat())
    assert held.status_code == 200, held.text
    assert held.json()["request"]["status"] == phase
    assert held.json()["card"]["status"] == "on_hold"
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json() == before
    if finish == "automatic":
        if consultation_backend == "mock":
            store.state().cards[UUID(report_id)].hold_until = store.now().date()
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), {"id": report_id})
        assert detail(client, director, report_id)["card"]["status"] == "pending"
    else:
        response = decision(client, director, report_id, finish, version=2)
        assert response.status_code == 200, response.text
        assert response.json()["request"]["status"] == phase
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json() == before
    assert [n for n in notices(consultation_backend, rid) if str(n["recipient_id"]) == str(seed.PARENT)] == parent_notices
    if finish != "acknowledge":
        acknowledged = decision(client, director, report_id, "acknowledge", version=3)
        assert acknowledged.status_code == 200, acknowledged.text
    final = detail(client, director, report_id)
    assert final["card"]["status"] == "done"
    event = next(e for e in final["timeline"] if e["action"] == "report_acknowledged")
    assert event["card_id"] == report_id and event["from_status"] is None and event["to_status"] is None
    if phase == "needs_info":
        assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert book(client, teacher, cid, slots[0]).status_code == 200


def test_acknowledge_only_accepts_consultation_report_and_is_idempotent_per_version(client, parent, teacher, director):
    rid, cid = create(client, parent, teacher, type="consultation", body="[TEST] 상담 다쳤어요")
    report_id = next(row["id"] for row in client.get(BASE+"/cards?size=100", headers=director).json()["items"]
                     if row["request_id"] == rid and row["kind"] == "director_report")
    err(decision(client, teacher, cid, "acknowledge"), 409, "INVALID_TRANSITION")
    err(decision(client, director, report_id, "acknowledge", version=9), 409, "CARD_VERSION_CONFLICT")
    response = decision(client, director, report_id, "acknowledge")
    assert response.status_code == 200, response.text
    err(decision(client, director, report_id, "acknowledge"), 409, "ALREADY_DECIDED")
    assert response.json()["request"]["status"] == "needs_info"
    assert len([e for e in detail(client, director, report_id)["timeline"] if e["action"] == "report_acknowledged"]) == 1
    other_rid, _ = create(client, parent, teacher, body="[TEST] 민원 아이 다쳤어요")
    other_report = next(row["id"] for row in client.get(BASE+"/cards?size=100", headers=director).json()["items"]
                        if row["request_id"] == other_rid and row["kind"] == "director_report")
    err(decision(client, director, other_report, "acknowledge"), 409, "INVALID_TRANSITION")


def test_dismiss_consultation_releases_chosen_holds(client, parent, teacher, consultation_backend):
    rid, cid, slots = prepare(client, parent, teacher)
    assert choose(client, parent, rid, slots[:2]).status_code == 200
    response = decision(client, teacher, cid, "dismiss", reason_code="policy", reason_text="[TEST] 반려")
    assert response.status_code == 200, response.text
    assert detail(client, teacher, cid)["parent_choices"] == []
    if consultation_backend == "mock":
        assert all(store.state().slots[s["id"]].status == "discarded" for s in slots[:2])
    else:
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND status='chosen_by_parent'"),
                                     {"id": cid}) == 0
    _, _, offered = prepare(client, parent, teacher)
    assert offered[0]["period"] == slots[0]["period"]


@pytest.mark.parametrize("has_candidates", [False, True])
def test_unassigned_consultation_notifies_director_allows_choices_and_recovers_on_reassign(
    client, parent, teacher_other, director, consultation_backend, has_candidates
):
    from uuid import uuid4
    from app.modules.consultations.slots import propose_slots

    if consultation_backend == "mock":
        store.state().classroom_staff[:] = [s for s in store.state().classroom_staff if s.classroom_id != seed.CLASS_STAR]
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM classroom_staff WHERE classroom_id=:id"), {"id": seed.CLASS_STAR})
    response = client.post(BASE+"/requests", headers=parent,
                           json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD),
                                 "type": "consultation", "body": "[TEST] 담임 없는 반 상담"})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    cid = next(row["id"] for row in client.get(BASE+"/cards?size=100", headers=director).json()["items"]
               if row["request_id"] == rid and row["kind"] == "consult_slots")
    staff_notices = [n for n in notices(consultation_backend, rid) if n["kind"] == "new_card"]
    assert len(staff_notices) == 1 and str(staff_notices[0]["recipient_id"]) == str(seed.DIRECTOR)
    assert detail(client, director, cid)["card"]["status"] == "unassigned"
    if consultation_backend == "db" and has_candidates:
        with transaction() as connection:
            req = dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": rid}).mappings().one())
            propose_slots(connection, req, {"id": cid}, seed.TEACHER)
    elif not has_candidates:
        if consultation_backend == "mock":
            for slot in list(store.slots_of_request(UUID(rid))):
                del store.state().slots[slot.id]
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    if has_candidates:
        assert choose(client, parent, rid, before[:1]).status_code == 200
        assert detail(client, director, cid)["card"]["status"] == "unassigned"
    response = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                           json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 담당 지정"})
    assert response.status_code == 200, response.text
    after = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert len(after) == 3
    if not has_candidates:
        assert choose(client, parent, rid, after[:1]).status_code == 200
    assert book(client, teacher_other, cid, after[0], version=2).status_code == 200
    if consultation_backend == "mock":
        booking = store.confirmed_booking_of(UUID(rid))
        assert booking.teacher_id == seed.TEACHER_OTHER and booking.confirmed_by == seed.TEACHER_OTHER
    else:
        with transaction() as connection:
            assert connection.execute(text("SELECT teacher_id,confirmed_by FROM consultation_bookings WHERE request_id=:id"),
                                      {"id": rid}).one() == (seed.TEACHER_OTHER, seed.TEACHER_OTHER)


def test_active_time_rule_limits_candidates_in_both_backends(client, parent, teacher, consultation_backend):
    """[TEST] 켠 slot_unavailable 규칙의 after가 모의·DB 후보에 똑같이 들어가요. 끈 규칙·다른 이유는 읽지 않아요."""
    from uuid import uuid4
    rules = [("slot_unavailable", "active", {"after": "16:00"}), ("slot_unavailable", "off", {"before": "10:00"}),
             ("tone", "active", {"before": "10:00"})]
    if consultation_backend == "db":
        import json
        with transaction() as connection:
            for code, status, rule in rules:
                connection.execute(text("""INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
                    VALUES (:org,:owner,:code,'[TEST] 시간 규칙',CAST(:rule AS jsonb),:status)"""),
                    {"org": seed.ORG, "owner": seed.TEACHER, "code": code, "rule": json.dumps(rule), "status": status})
    else:
        from app.mock.records import Rule
        for code, status, rule in rules:
            row = Rule(uuid4(), seed.ORG, seed.TEACHER, code, "[TEST] 시간 규칙", rule, status=status)
            store.state().rules[row.id] = row
    _, _, slots = prepare(client, parent, teacher)
    assert all(datetime.fromisoformat(s["period"]["start"]).astimezone(store.KST).hour >= 16 for s in slots)


@pytest.fixture
def audio_context(consultation_backend, tmp_path, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    from agents import consultations as analysis
    from app.core import consultation_notes as notes, media, jobs
    from app.core.db import get_engine
    from tests.integration.api.test_consultation_reminders import booking

    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(notes, "settings", replace(notes.settings, consultation_analyzer="stub"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    from app.mock import consents as mock_consents
    from app.modules.consents import consents as db_consents
    monkeypatch.setattr(backend, "consents", db_consents if consultation_backend == "db" else mock_consents)
    ctx = SimpleNamespace(engine=get_engine() if consultation_backend == "db" else None)
    ctx.bid, ctx.rid = booking(ctx)
    ctx.audio = analysis.FIXTURES / "consult-01.mp3"
    ctx.url = f"{BASE}/consultations/{ctx.bid}"
    ctx.root = tmp_path
    return ctx


def audio_upload(client, teacher, ctx, data=None, **kwargs):
    return client.post(ctx.url+"/recordings", headers=teacher,
                       files={"file": ("../private.mp3", ctx.audio.read_bytes() if data is None else data)}, **kwargs)


def audio_saved(ctx):
    if ctx.engine is None:
        return store.state().consultation_notes[ctx.bid].copy()
    with ctx.engine.connect() as c:
        return dict(c.execute(text("SELECT * FROM consultation_notes WHERE booking_id=:id"),
                              {"id": ctx.bid}).mappings().one())


def test_consultation_recording_draft_edit_confirm_and_delete(audio_context, client, teacher, parent, monkeypatch):
    from agents import consultations as analysis
    from app.core import media
    ctx = audio_context
    assert client.get(ctx.url+"/note", headers=teacher).status_code == 404
    accepted = audio_upload(client, teacher, ctx)
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["status"] == "pending" and accepted.json()["content"] is None
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["created_by"] == str(seed.TEACHER)
    assert note["content"]["sensitive_mentions"][0]["kind"] == "health"
    assert len(note["content"]["summary"].splitlines()) == 3
    assert "기침약" in note["ai_original"]["transcript"]
    original = note["ai_original"]
    path = media.path(audio_saved(ctx)["audio_path"])
    assert path.is_file() and path.parent == ctx.root / ("mock" if ctx.engine is None else "") / "consultations"
    assert "private.mp3" not in str(path)
    assert audio_upload(client, teacher, ctx).status_code == 409
    note["content"]["summary"] = "[TEST] 담임이 확인한 기록"
    edit = client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"]})
    assert edit.status_code == 200 and edit.json()["status"] == "draft"
    assert path.exists() and edit.json()["ai_original"] == original
    with monkeypatch.context() as patch:
        def fail_delete(_):
            raise OSError("[TEST] 삭제 일시 실패")
        patch.setattr(media, "remove", fail_delete)
        failed = client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"], "confirm": True})
        assert failed.status_code == 500
    assert path.exists() and client.get(ctx.url+"/note", headers=teacher).json()["status"] == "confirmed"
    confirm = client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"], "confirm": True})
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "confirmed" and confirm.json()["confirmed_by"] == str(seed.TEACHER)
    assert confirm.json()["confirmed_at"] and confirm.json()["ai_original"] == original
    assert not path.exists() and audio_saved(ctx)["audio_path"] is None
    assert client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"]}).status_code == 409
    assert audio_upload(client, teacher, ctx).status_code == 409
    assert "기침약" not in client.get(f"{BASE}/requests/{ctx.rid}", headers=parent).text
    assert analysis.transcribe(analysis.FIXTURES/"consult-02.mp3", stub=True).startswith("teacher: 아버님")


def test_unconfirmed_consultation_recording_expires_after_seven_days(audio_context, client, teacher):
    from datetime import timedelta
    from types import SimpleNamespace
    from app.core import consultation_notes as notes, media
    ctx = audio_context
    actor = SimpleNamespace(id=seed.TEACHER, org_id=seed.ORG, role="teacher")

    def age(days):
        with backend.consultation_notes.edit(actor, ctx.bid) as box:
            box["note"]["created_at"] -= timedelta(days=days)

    assert audio_upload(client, teacher, ctx).status_code < 300
    path = media.path(audio_saved(ctx)["audio_path"])
    assert path.exists() and notes.expire_unconfirmed() == 0 and path.exists()
    # 확정하지 않고 7일이 지나면 음성·받아쓴 글·초안을 통째로 지우고, 선생님은 다시 올릴 수 있다.
    age(8)
    assert notes.expire_unconfirmed() == 1 and not path.exists()
    assert client.get(ctx.url+"/note", headers=teacher).status_code == 404
    assert audio_upload(client, teacher, ctx).status_code < 300
    # 확정한 상담 기록은 원의 기록이라 지우지 않는다.
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert client.patch(ctx.url+"/note", headers=teacher,
                        json={"content": note["content"], "confirm": True}).status_code == 200
    age(8)
    assert notes.expire_unconfirmed() == 0
    assert client.get(ctx.url+"/note", headers=teacher).json()["status"] == "confirmed"


def test_consultation_recording_validation(audio_context, client, teacher, monkeypatch):
    from app.core import consultation_notes as notes
    ctx = audio_context
    for data in (b"", b"[TEST] not audio", b"ID3"+b"0"*notes.MAX_AUDIO_BYTES):
        assert audio_upload(client, teacher, ctx, data).status_code == 422
    assert client.post(ctx.url+"/recordings", headers=teacher).status_code == 422
    assert client.post(ctx.url+"/recordings", headers=teacher,
                       files=[("file", ("a.mp3", b"ID3")), ("file", ("b.mp3", b"ID3"))]).status_code == 422
    for data, extension in ((b"ID3[TEST]", "mp3"), (b"\xff\xfb[TEST]", "mp3"),
                            (b"RIFF0000WAVE[TEST]", "wav"), (b"0000ftypM4A [TEST]", "m4a"),
                            (b"0000ftypiso5[TEST]", "m4a"), (b"\x1a\x45\xdf\xa3[TEST]", "webm")):
        assert notes.inspect(data)["extension"] == extension
    assert not list(ctx.root.rglob("*.*"))
    from app.core.config import load_settings
    monkeypatch.setenv("CONSULTATION_ANALYZER", "typo")
    with pytest.raises(ValueError, match="CONSULTATION_ANALYZER"):
        load_settings()


def test_video_call_recording_webm_is_accepted(audio_context, client, teacher):
    """화상 상담 중 브라우저가 녹음한 webm을 파일 고르기 없이 올린 것과 같은 요청이에요."""
    ctx = audio_context
    accepted = client.post(ctx.url+"/recordings", headers=teacher,
                           files={"file": ("consult.webm", b"\x1a\x45\xdf\xa3[TEST]", "audio/webm")})
    assert accepted.status_code == 202 and accepted.json()["status"] == "pending"
    assert [f.suffix for f in ctx.root.rglob("*.webm")] == [".webm"]


def test_unregistered_mp3_accepted_then_stub_fails(audio_context, client, teacher):
    ctx = audio_context
    accepted = audio_upload(client, teacher, ctx, ctx.audio.read_bytes() + b"[TEST]")
    assert accepted.status_code == 202 and accepted.json()["status"] == "pending"
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "failed" and "시험용 분석(stub)" in note["failure_reason"]
    retry = client.post(ctx.url+"/recordings", headers=teacher, data={"virtual": "false"},
                        files={"file": ("test.mp3", ctx.audio.read_bytes())})
    assert retry.status_code == 202 and audio_saved(ctx)["status"] == "draft"


@pytest.mark.parametrize("status", ["done", "cancelled"])
def test_recording_rejects_closed_booking(audio_context, client, teacher, teacher_other, monkeypatch, status):
    from dataclasses import replace
    from app.core import config
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    ctx = audio_context
    if ctx.engine is None:
        store.state().bookings[ctx.bid].status = status
    else:
        with ctx.engine.begin() as c:
            c.execute(text("UPDATE consultation_bookings SET status=:status WHERE id=:id"),
                      {"status": status, "id": ctx.bid})
    err(audio_upload(client, teacher_other, ctx), 403, "FORBIDDEN_ROLE")  # 권한 확인이 먼저예요.
    err(audio_upload(client, teacher, ctx), 409, "INVALID_TRANSITION")
    assert not list(ctx.root.rglob("*.*"))
    err(client.get(ctx.url+"/note", headers=teacher), 404, "NOT_FOUND")


def test_recording_requires_current_consent(audio_context, client, teacher, consultation_backend):
    from tests.integration.api.test_consents import expire
    expire(consultation_backend, seed.TEACHER)
    err(audio_upload(client, teacher, audio_context), 403, "CONSENT_REQUIRED")
    assert not list(audio_context.root.rglob("*.*"))


@pytest.mark.parametrize("old_item", ["child_info", "ai_processing"])
def test_recording_checks_booking_parent_ai_consent(audio_context, client, teacher, old_item):
    from app.core.constants import CONSENT_VERSION
    ctx = audio_context
    # 다른 보호자가 동의했어도 예약한 보호자의 현재 필수 항목을 모두 확인해요.
    if ctx.engine is None:
        state = store.state()
        state.children[seed.CHILD].guardian_ids.append(seed.PARENT_OTHER)
        key = (seed.ORG, seed.PARENT, old_item, CONSENT_VERSION)
        state.consents[seed.ORG, seed.PARENT, old_item, "previous"] = state.consents.pop(key)
    else:
        with ctx.engine.begin() as c:
            c.execute(text("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                VALUES (:org,:child,:other,'other')"""), {"org": seed.ORG, "child": seed.CHILD, "other": seed.PARENT_OTHER})
            c.execute(text("""UPDATE user_consents SET terms_version='previous'
                WHERE user_id=:parent AND terms_version=:version AND item=:item"""),
                {"parent": seed.PARENT, "version": CONSENT_VERSION, "item": old_item})
    response = audio_upload(client, teacher, ctx)
    err(response, 422, "VALIDATION_FAILED")
    if old_item == "child_info":
        assert response.json()["error"]["details"]["problem"] == "보호자가 필수 항목을 모두 확인·동의해야 상담 녹음을 올릴 수 있어요."
    else:
        assert response.json()["error"]["details"]["problem"] == "보호자가 AI 처리에 동의해야 상담 녹음을 올릴 수 있어요."
    assert not list(ctx.root.rglob("*.*"))
    err(client.get(ctx.url+"/note", headers=teacher), 404, "NOT_FOUND")


def test_recording_rejects_missing_guardian_link(audio_context, client, teacher):
    ctx = audio_context
    if ctx.engine is None:
        store.state().children[seed.CHILD].guardian_ids.remove(seed.PARENT)
    else:
        with ctx.engine.begin() as c:
            c.execute(text("DELETE FROM child_guardians WHERE child_id=:child AND user_id=:parent"),
                      {"child": seed.CHILD, "parent": seed.PARENT})
    err(audio_upload(client, teacher, ctx), 422, "VALIDATION_FAILED")
    assert not list(ctx.root.rglob("*.*"))


def test_consultation_recording_permissions_all_operations(audio_context, client, teacher, parent, director,
                                                          teacher_other, parent_other):
    from uuid import uuid4
    from app.core.auth import CurrentUser, current_user
    from app.main import app
    ctx = audio_context
    assert audio_upload(client, teacher, ctx).status_code == 202
    content = client.get(ctx.url+"/note", headers=teacher).json()["content"]
    for auth in (parent, parent_other, director, teacher_other):
        assert audio_upload(client, auth, ctx).status_code == 403
        assert client.get(ctx.url+"/note", headers=auth).status_code == 403
        assert client.patch(ctx.url+"/note", headers=auth, json={"content": content, "confirm": True}).status_code == 403
    assert client.get(ctx.url+"/note").status_code == 401
    # 다른 원 교사는 실제 계정 없이 인증 의존성만 바꿔 404와 거부 이력을 확인해요.
    foreign = uuid4()
    if ctx.engine:
        with ctx.engine.begin() as c:
            c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"), {"id": foreign})
            c.execute(text("INSERT INTO users(id,org_id,role,display_name,login_id,password_hash) "
                           "VALUES (:id,:id,'teacher','[TEST]',:login,'[TEST]')"), {"id": foreign, "login": str(foreign)})
    app.dependency_overrides[current_user] = lambda: CurrentUser(id=foreign, org_id=foreign, role="teacher")
    try:
        assert audio_upload(client, teacher, ctx).status_code == 404
        assert client.get(ctx.url+"/note").status_code == 404
        assert client.patch(ctx.url+"/note", json={"content": content}).status_code == 404
    finally:
        app.dependency_overrides.pop(current_user)
    assert client.get(f"{BASE}/consultations/{uuid4()}/note", headers=teacher).status_code == 404


@pytest.mark.parametrize("line_count", [2, 6])
def test_consultation_recording_keeps_summary_outside_three_to_five_lines(
        audio_context, client, teacher, monkeypatch, line_count):
    from agents import consultations as analysis

    original = analysis.summarize
    summary = "\n".join(f"[TEST] 요약 {i}" for i in range(line_count))
    def summarize(*args, **kwargs):
        return {**original(*args, **kwargs), "summary": summary}
    monkeypatch.setattr(analysis, "summarize", summarize)
    assert audio_upload(client, teacher, audio_context).status_code == 202
    note = client.get(audio_context.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["failure_reason"] is None
    assert note["content"]["summary"] == note["ai_original"]["content"]["summary"] == summary
    assert note["ai_original"]["transcript"]


def test_consultation_recording_failures_reupload_and_queue_failure(audio_context, client, teacher, monkeypatch):
    from dataclasses import replace
    from agents import consultations as analysis
    from app import worker
    from app.core import jobs, media
    ctx = audio_context
    for function in ("transcribe", "summarize"):
        with monkeypatch.context() as patch:
            def fail(*args, **kwargs):
                raise RuntimeError("[TEST] private transcript and secret")
            patch.setattr(analysis, function, fail)
            assert audio_upload(client, teacher, ctx).status_code == 202
        failed = client.get(ctx.url+"/note", headers=teacher).json()
        assert failed["status"] == "failed" and "secret" not in str(failed)
        assert failed["failure_message"] and "RuntimeError" not in failed["failure_message"]
        if function == "transcribe":
            assert "RuntimeError" in failed["failure_reason"] and failed["ai_original"] is None
        else:  # 받아쓰기가 끝났으면 그 글은 남겨 선생님이 직접 적을 수 있다.
            assert failed["failure_message"] == failed["failure_reason"]
            assert "요약을 만들지 못했어요" in failed["failure_reason"] and failed["ai_original"]["transcript"]
        previous = media.path(audio_saved(ctx)["audio_path"])
        assert previous.exists()
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "summarize", lambda *args, **kwargs: {"summary": "[TEST] invalid"})
        assert audio_upload(client, teacher, ctx).status_code == 202
        assert not previous.exists()
        assert client.get(ctx.url+"/note", headers=teacher).json()["status"] == "failed"
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
        def broken(**kwargs):
            raise ConnectionError("[TEST] private broker")
        patch.setattr(worker.consultation_note, "apply_async", broken)
        assert audio_upload(client, teacher, ctx).status_code == 202
        failure = client.get(ctx.url+"/note", headers=teacher).json()
        assert failure["status"] == "failed" and "전달" in failure["failure_reason"]
    assert audio_upload(client, teacher, ctx, (analysis.FIXTURES/"consult-02.mp3").read_bytes()).status_code == 202
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["content"]["sensitive_mentions"] == []
    assert "아버님" in note["ai_original"]["transcript"]


def test_consultation_recording_queue_idempotence_and_recovery(audio_context, client, teacher, monkeypatch):
    from dataclasses import replace
    from datetime import timedelta
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    from uuid import UUID
    from types import SimpleNamespace
    from app import worker
    from agents import consultations as analysis
    from app.core import consultation_notes as notes, jobs, media
    ctx = audio_context
    captured = []
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
    monkeypatch.setattr(worker.consultation_note, "apply_async", lambda **kw: captured.append(kw))
    note = audio_upload(client, teacher, ctx).json()
    assert captured == [{"args": [note["id"]], "retry": False}]
    started, release = Event(), Event()
    original = analysis.transcribe
    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(15)
        return original(*args, **kwargs)
    with ThreadPoolExecutor(2) as pool, monkeypatch.context() as patch:
        patch.setattr(analysis, "transcribe", blocked)
        running = pool.submit(notes.run, note["id"])
        try:
            assert started.wait(15)
            assert client.get(ctx.url+"/note", headers=teacher).json()["status"] == "processing"
            assert audio_upload(client, teacher, ctx).status_code == 409
            assert pool.submit(notes.run, note["id"]).result(timeout=5) is None
            # 중단된 작업은 5분 뒤 재업로드하며, 늦은 옛 결과는 새 초안을 덮지 못해요.
            with backend.consultation_notes.edit(SimpleNamespace(
                    id=seed.TEACHER, org_id=seed.ORG, role="teacher"), ctx.bid) as box:
                box["note"]["updated_at"] -= timedelta(minutes=6)
            previous = media.path(audio_saved(ctx)["audio_path"])
            new = audio_upload(client, teacher, ctx).json()
            assert new["status"] == "pending" and new["id"] != note["id"] and not previous.exists()
        finally:
            release.set()
        running.result(timeout=15)
    assert audio_saved(ctx)["id"] == UUID(new["id"]) and audio_saved(ctx)["status"] == "pending"
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
    worker.consultation_note.apply(args=[new["id"]]).get()
    assert audio_saved(ctx)["status"] == "draft"
    # 재전달돼도 이미 만든 초안은 그대로예요.
    worker.consultation_note.apply(args=[new["id"]]).get()
    assert audio_saved(ctx)["status"] == "draft"


def second_audio():
    from agents import consultations as analysis
    return (analysis.FIXTURES / "consult-02.mp3").read_bytes()


def test_second_recording_continues_the_same_note(audio_context, client, teacher, monkeypatch):
    """[TEST] 창이 닫혔다 다시 들어와 녹음한 뒷부분은 같은 기록에 순서대로 이어져요."""
    from agents import consultations as analysis
    from app.core import media
    ctx, read = audio_context, []
    original = analysis.transcribe
    monkeypatch.setattr(analysis, "transcribe", lambda path, **kw: read.append(path.name) or original(path, **kw))
    first = audio_upload(client, teacher, ctx).json()
    front = client.get(ctx.url+"/note", headers=teacher).json()
    front_file = media.path(audio_saved(ctx)["audio_path"])
    again = audio_upload(client, teacher, ctx, second_audio())
    assert again.status_code == 202, again.text
    assert again.json()["status"] == "pending" and again.json()["id"] == first["id"]
    note = client.get(ctx.url+"/note", headers=teacher).json()
    last = analysis.registered(second_audio())["summary_stub"]
    assert note["status"] == "draft" and note["failure_reason"] is None
    text_ = note["ai_original"]["transcript"]
    assert text_.startswith(front["ai_original"]["transcript"] + "\n") and "아버님" in text_[len(front["ai_original"]["transcript"]):]
    assert note["content"]["summary"] == front["content"]["summary"] + "\n" + last["summary"]
    assert note["content"] == note["ai_original"]["content"] and "adding" not in note["ai_original"]
    # 앞 음성은 다시 받아쓰지 않고, 남은 음성은 확정할 때 지워요.
    path = media.path(audio_saved(ctx)["audio_path"])
    assert read == [front_file.name, path.name] and path.exists() and not front_file.exists()
    assert client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"], "confirm": True}).status_code == 200
    assert not any(p.is_file() for p in ctx.root.rglob("*"))


@pytest.mark.parametrize("confirm", [False, True])
def test_second_recording_never_overwrites_teacher_words(audio_context, client, teacher, confirm):
    ctx = audio_context
    audio_upload(client, teacher, ctx)
    content = client.get(ctx.url+"/note", headers=teacher).json()["content"]
    if not confirm:
        content["summary"] = "[TEST] 담임이 고친 요약"
    saved = client.patch(ctx.url+"/note", headers=teacher, json={"content": content, "confirm": confirm}).json()
    reason = "확정한" if confirm else "선생님이 고친"
    for response in (audio_upload(client, teacher, ctx, second_audio()),
                     client.post(ctx.url+"/recording-status", headers=teacher, json={"recording": True})):
        err(response, 409, "INVALID_TRANSITION")
        assert reason in response.json()["error"]["details"]["problem"]
    assert client.get(ctx.url+"/note", headers=teacher).json() == saved


@pytest.mark.parametrize("step", ["transcribe", "summarize", "queue"])
def test_failed_second_recording_keeps_the_front(audio_context, client, teacher, monkeypatch, step):
    from dataclasses import replace
    from agents import consultations as analysis
    from app import worker
    from app.core import jobs
    ctx = audio_context
    audio_upload(client, teacher, ctx)
    front = client.get(ctx.url+"/note", headers=teacher).json()

    def broken(*args, **kwargs):
        raise RuntimeError("[TEST] private transcript and secret")
    with monkeypatch.context() as patch:
        if step == "queue":
            patch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
            patch.setattr(worker.consultation_note, "apply_async", broken)
        else:
            patch.setattr(analysis, step, broken)
        assert audio_upload(client, teacher, ctx, second_audio()).status_code == 202
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["content"] == front["content"]
    assert note["ai_original"]["content"] == front["ai_original"]["content"] and "secret" not in str(note)
    assert "뒷부분" in note["failure_reason"]
    before, after = front["ai_original"]["transcript"], note["ai_original"]["transcript"]
    assert after.startswith(before + "\n") and "아버님" in after if step == "summarize" else after == before
    # 담임이 저장하면 안내가 사라져요.
    saved = client.patch(ctx.url+"/note", headers=teacher, json={"content": note["content"]}).json()
    assert saved["status"] == "draft" and saved["failure_reason"] is None


def test_second_recording_continues_after_failed_summary(audio_context, client, teacher, monkeypatch):
    from agents import consultations as analysis
    ctx = audio_context
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "summarize", lambda *args, **kwargs: {"summary": "[TEST] invalid"})
        audio_upload(client, teacher, ctx)
    before = client.get(ctx.url+"/note", headers=teacher).json()
    assert before["status"] == "failed" and before["ai_original"]["transcript"]
    assert audio_upload(client, teacher, ctx, second_audio()).status_code == 202
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["failure_reason"] is None
    assert note["ai_original"]["transcript"].startswith(before["ai_original"]["transcript"] + "\n")


def heard(data):
    from agents import consultations as analysis
    from agents.guardrails.sensitive import mask_sensitive
    return mask_sensitive("\n".join(f"{role}: {line}" for role, line in analysis.registered(data)["lines"]))


def six_minutes_later(ctx):
    from datetime import timedelta
    from types import SimpleNamespace
    with backend.consultation_notes.edit(SimpleNamespace(id=seed.TEACHER, org_id=seed.ORG, role="teacher"), ctx.bid) as box:
        box["note"]["updated_at"] -= timedelta(minutes=6)


@pytest.mark.parametrize("step", ["transcribe", "summarize", "stuck"])
def test_retrying_the_same_back_audio_keeps_the_front(audio_context, client, teacher, monkeypatch, step):
    """[TEST] 실패한 뒷부분을 같은 파일로 다시 올려도 앞 대본이 남고, 뒷부분은 한 번만 들어가요."""
    from dataclasses import replace
    from agents import consultations as analysis
    from app import worker
    from app.core import jobs
    ctx, read, back = audio_context, [], second_audio()

    def broken(*args, **kwargs):
        raise RuntimeError("[TEST]")
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "summarize", broken)
        first = audio_upload(client, teacher, ctx).json()
        front = client.get(ctx.url+"/note", headers=teacher).json()["ai_original"]["transcript"]
        if step == "transcribe":
            patch.setattr(analysis, "transcribe", broken)
        elif step == "stuck":
            patch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
            patch.setattr(worker.consultation_note, "apply_async", lambda **kw: None)
        for _ in range(2):  # 거듭 실패해도 같아요.
            assert audio_upload(client, teacher, ctx, back).status_code == 202
            if step == "stuck":
                six_minutes_later(ctx)
            failed = client.get(ctx.url+"/note", headers=teacher).json()
            assert failed["status"] == "failed" and failed["id"] == first["id"]
            assert set(failed["ai_original"]) == {"transcript", "content"}
            kept = failed["ai_original"]["transcript"]
            assert kept.startswith(front + "\n") and kept.count("아버님") if step == "summarize" else kept == front
    original = analysis.transcribe
    monkeypatch.setattr(analysis, "transcribe", lambda path, **kw: read.append(path.name) or original(path, **kw))
    assert audio_upload(client, teacher, ctx, back).status_code == 202
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["failure_reason"] is None and note["id"] == first["id"]
    assert note["ai_original"]["transcript"] == front + "\n" + heard(back)
    assert len(read) == (0 if step == "summarize" else 1)  # 이미 받아쓴 음성은 다시 받아쓰지 않아요.


@pytest.mark.parametrize("step", ["transcribe", "summarize", "queue", "stuck"])
def test_retrying_back_audio_on_a_draft(audio_context, client, teacher, monkeypatch, step):
    """[TEST] 대본에 못 들어간 뒷부분은 같은 파일로 다시 이어 붙이고, 이미 들어간 뒷부분만 올라간 것으로 답해요."""
    from dataclasses import replace
    from agents import consultations as analysis
    from app import worker
    from app.core import jobs
    ctx, back = audio_context, second_audio()
    first = audio_upload(client, teacher, ctx).json()
    front = client.get(ctx.url+"/note", headers=teacher).json()

    def broken(*args, **kwargs):
        raise RuntimeError("[TEST]")
    with monkeypatch.context() as patch:
        if step in ("queue", "stuck"):
            patch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
            patch.setattr(worker.consultation_note, "apply_async", broken if step == "queue" else lambda **kw: None)
        else:
            patch.setattr(analysis, step, broken)
        assert audio_upload(client, teacher, ctx, back).status_code == 202
    if step == "stuck":
        six_minutes_later(ctx)
    failed = client.get(ctx.url+"/note", headers=teacher).json()
    assert failed["status"] == "draft" and failed["content"] == front["content"] and failed["failure_reason"]
    assert set(failed["ai_original"]) == set(front["ai_original"])
    again = audio_upload(client, teacher, ctx, back)
    if step == "summarize":
        err(again, 409, "INVALID_TRANSITION")
        assert again.json()["error"]["details"]["uploaded"] is True
        return
    assert again.status_code == 202, again.text
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["failure_reason"] is None and note["id"] == first["id"]
    assert note["ai_original"]["transcript"] == front["ai_original"]["transcript"] + "\n" + heard(back)
    assert audio_upload(client, teacher, ctx, back).json()["error"]["details"]["uploaded"] is True


def test_unmerged_back_audio_is_not_called_uploaded_after_teacher_edit(audio_context, client, teacher, monkeypatch):
    from agents import consultations as analysis
    ctx = audio_context
    audio_upload(client, teacher, ctx)
    content = client.get(ctx.url+"/note", headers=teacher).json()["content"]

    def broken(*args, **kwargs):
        raise RuntimeError("[TEST]")
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "transcribe", broken)
        audio_upload(client, teacher, ctx, second_audio())
    content["summary"] = "[TEST] 담임이 고친 요약"
    saved = client.patch(ctx.url+"/note", headers=teacher, json={"content": content}).json()
    refused = audio_upload(client, teacher, ctx, second_audio())
    err(refused, 409, "INVALID_TRANSITION")
    details = refused.json()["error"]["details"]
    assert "선생님이 고친" in details["problem"] and not details.get("uploaded")
    assert client.get(ctx.url+"/note", headers=teacher).json() == saved


def test_new_audio_after_failed_back_summary_is_transcribed(audio_context, client, teacher, monkeypatch):
    from agents import consultations as analysis
    ctx = audio_context

    def broken(*args, **kwargs):
        raise RuntimeError("[TEST]")
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "summarize", broken)
        audio_upload(client, teacher, ctx)
        audio_upload(client, teacher, ctx, second_audio())
    before = client.get(ctx.url+"/note", headers=teacher).json()["ai_original"]["transcript"]
    summary = analysis.registered(second_audio())["summary_stub"]
    monkeypatch.setattr(analysis, "summarize", lambda *args, **kwargs: summary)
    assert audio_upload(client, teacher, ctx).status_code == 202
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft"
    assert note["ai_original"]["transcript"] == before + "\n" + heard(ctx.audio.read_bytes())


@pytest.mark.parametrize("late", ["draft", "failed"])
def test_late_back_job_never_touches_the_next_recording(audio_context, client, teacher, monkeypatch, late):
    """[TEST] 5분을 넘긴 뒷부분 작업이 늦게 끝나도 그다음 녹음의 처리와 결과가 그대로예요."""
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from threading import Event
    from agents import consultations as analysis
    from app import worker
    from app.core import consultation_notes as notes, jobs
    ctx = audio_context
    first = audio_upload(client, teacher, ctx).json()
    front = client.get(ctx.url+"/note", headers=teacher).json()["ai_original"]["transcript"]
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
    monkeypatch.setattr(worker.consultation_note, "apply_async", lambda **kw: None)
    steps = [(Event(), Event()), (Event(), Event())]
    waiting = iter(steps)

    def transcribe(path, **kwargs):
        number = steps.index(step := next(waiting))
        step[0].set()
        assert step[1].wait(15)
        if number == 0 and late == "failed":
            raise RuntimeError("[TEST] 늦은 실패")
        return ["[TEST] 늦은 B", "[TEST] 새 C"][number]
    monkeypatch.setattr(analysis, "transcribe", transcribe)
    monkeypatch.setattr(analysis, "summarize", lambda text_, **kwargs: dict(
        summary=text_[-20:], parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None))
    with ThreadPoolExecutor(2) as pool:
        try:
            assert audio_upload(client, teacher, ctx, second_audio()).status_code == 202
            old = pool.submit(notes.run, first["id"])
            assert steps[0][0].wait(15)
            six_minutes_later(ctx)
            assert audio_upload(client, teacher, ctx, b"\x1a\x45\xdf\xa3[TEST]").json()["id"] == first["id"]
            new = pool.submit(notes.run, first["id"])
            assert steps[1][0].wait(15)
            before = audio_saved(ctx)
            steps[0][1].set()
            old.result(timeout=15)
            assert audio_saved(ctx) == before
            assert client.get(ctx.url+"/note", headers=teacher).json()["status"] == "processing"
        finally:
            for _, release in steps:
                release.set()
        new.result(timeout=15)
    note = client.get(ctx.url+"/note", headers=teacher).json()
    assert note["status"] == "draft" and note["failure_reason"] is None
    assert note["ai_original"]["transcript"] == front + "\n[TEST] 새 C"


def test_second_recording_waits_and_reopens_the_front_when_stuck(audio_context, client, teacher, monkeypatch):
    from dataclasses import replace
    from app import worker
    from app.core import consultation_notes as notes, jobs
    ctx, third = audio_context, b"\x1a\x45\xdf\xa3[TEST]"
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
    monkeypatch.setattr(worker.consultation_note, "apply_async", lambda **kw: None)
    note = audio_upload(client, teacher, ctx).json()
    for step in ("front", "back"):  # 앞부분을 정리하는 동안에도, 뒷부분을 정리하는 동안에도 다음 녹음은 기다려요.
        waiting = audio_upload(client, teacher, ctx, third)
        err(waiting, 409, "INVALID_TRANSITION")
        assert waiting.json()["error"]["details"]["uploaded"] is False
        same = audio_upload(client, teacher, ctx, None if step == "front" else second_audio())
        assert same.status_code == 409 and same.json()["error"]["details"]["uploaded"] is True
        if step == "front":
            notes.run(note["id"])
            draft = client.get(ctx.url+"/note", headers=teacher).json()
            assert audio_upload(client, teacher, ctx, second_audio()).status_code == 202
    err(client.patch(ctx.url+"/note", headers=teacher, json={"content": draft["content"]}), 409, "INVALID_TRANSITION")
    # 뒷부분을 정리하던 일이 멈추면 5분 뒤 앞부분 초안을 다시 고칠 수 있고, 늦게 끝난 결과는 고친 글을 덮지 못해요.
    claimed = backend.consultation_notes.claim(audio_saved(ctx)["id"])
    assert client.get(ctx.url+"/note", headers=teacher).json()["status"] == "processing"
    six_minutes_later(ctx)
    stuck = client.get(ctx.url+"/note", headers=teacher).json()
    assert stuck["status"] == "draft" and "뒷부분" in stuck["failure_reason"] and stuck["ai_original"] == draft["ai_original"]
    draft["content"]["summary"] = "[TEST] 담임이 적은 요약"
    edited = client.patch(ctx.url+"/note", headers=teacher, json={"content": draft["content"]})
    assert edited.status_code == 200, edited.text
    backend.consultation_notes.finish(claimed, status="draft", ai_original={"transcript": "[TEST] 늦은 결과", "content": {}},
                                      content={}, failure_reason=None)
    assert client.get(ctx.url+"/note", headers=teacher).json() == edited.json()


def test_parent_list_carries_booked_start_for_buddy(client, parent, teacher):
    """묻고 전하기가 '다음 주 상담'을 보낸 날이 아니라 잡힌 시각으로 찾게 목록에 시작 시각을 실어요"""
    rid, cid, slots = prepare(client, parent, teacher)
    row = lambda: next(i for i in client.get(f"{BASE}/requests", headers=parent).json()["items"] if i["id"] == rid)  # noqa: E731
    assert row()["consult_start"] is None and row()["created_at"]
    choose(client, parent, rid, slots[:1])
    assert book(client, teacher, cid, slots[0]).status_code == 200
    got = datetime.fromisoformat(row()["consult_start"])
    assert got == datetime.fromisoformat(slots[0]["period"]["start"])


def test_old_candidate_is_removed_after_teacher_adds_meeting(client, parent, teacher, consultation_backend, monkeypatch):
    if consultation_backend == "db":
        from app.modules.consultations import busy_blocks
    else:
        from app.mock import busy_blocks
    monkeypatch.setattr(backend, "busy_blocks", busy_blocks)
    rid, cid, slots = prepare(client, parent, teacher)
    taken = slots[0]
    meeting = client.post(f"{BASE}/staff/busy-blocks", headers=teacher, json={
        "start_at": taken["period"]["start"], "end_at": taken["period"]["end"], "kind": "meeting"})
    assert meeting.status_code == 201, meeting.text
    offered = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert taken["id"] not in [s["id"] for s in offered]
    err(choose(client, parent, rid, [taken]), 409, "SLOT_TAKEN")
    assert choose(client, parent, rid, slots[1:2]).status_code == 200
