"""[TEST] 보호자 목록(M028), 시드 식단표 제목(M110), 늦은 등원 확인(M011) DB 시험이에요."""

from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app.core.schedule import KST
from app.mock import seed
from db.seeds.documents import seed_documents
from tests.integration.api.test_a_review_api import URL as REVIEW_URL, prepare, request_source
from tests.integration.db.test_cards import BASE, auth


def _insert_consult(conn, title, *, status, mode, start, booking_status):
    rid, cid, bid = uuid4(), uuid4(), uuid4()
    end = start + timedelta(minutes=30)
    conn.execute(text("""
        INSERT INTO requests(id, org_id, classroom_id, child_id, requester_id, client_request_id, type, title, body,
                             status, assignee_id, consult_mode, created_at, updated_at)
        VALUES (:rid, :org, :room, :child, :parent, :key, 'consultation', :title, :body,
                :status, :teacher, :mode, :created, :updated)
    """), dict(rid=rid, org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, parent=seed.PARENT,
               key=str(uuid4()), title=title, body=title, status=status, teacher=seed.TEACHER,
               mode=mode, created=start - timedelta(days=2), updated=start - timedelta(days=1)))
    conn.execute(text("""
        INSERT INTO cards(id, org_id, request_id, kind, status, assignee_id, draft, version, created_at, updated_at, closed_at)
        VALUES (:cid, :org, :rid, 'consult_slots', 'done', :teacher, '{}', 2, :created, :updated, :updated)
    """), dict(cid=cid, org=seed.ORG, rid=rid, teacher=seed.TEACHER,
               created=start - timedelta(days=2), updated=start - timedelta(days=1)))
    if booking_status is not None:
        conn.execute(text("""
            INSERT INTO consultation_bookings(id, org_id, request_id, teacher_id, room_id, period, status,
                                              confirmed_by, mode, video_room, created_at)
            VALUES (:bid, :org, :rid, :teacher, :room, tstzrange(:start, :end, '[)'), :bstatus,
                    :teacher, :bmode, :vroom, :created)
        """), dict(bid=bid, org=seed.ORG, rid=rid, teacher=seed.TEACHER, room=seed.ROOM,
                   start=start, end=end, bstatus=booking_status, bmode=mode,
                   vroom=("v" * 32) if mode == "video" else None, created=start - timedelta(days=1)))
    return str(rid)


def test_m028_db_parent_list_returns_consult_mode_and_start(db_client, seeded_db):
    base = datetime.now(KST).replace(minute=0, second=0, microsecond=0) - timedelta(days=3)
    with seeded_db.begin() as conn:
        in_person_id = _insert_consult(conn, "[TEST] 대면 완료 상담", status="completed", mode="in_person",
                                       start=base, booking_status="done")
        video_id = _insert_consult(conn, "[TEST] 화상 완료 상담", status="completed", mode="video",
                                   start=base + timedelta(hours=2), booking_status="done")
        cancelled_id = _insert_consult(conn, "[TEST] 취소된 화상 신청", status="rejected", mode="video",
                                       start=base + timedelta(hours=4), booking_status="cancelled")
        # 예약 방식이 요청 희망 방식(video)과 다른 경우 예약 방식(in_person)이 우선한다.
        switched_id = _insert_consult(conn, "[TEST] 방식 변경 상담", status="sent_or_booked", mode="in_person",
                                      start=base + timedelta(days=5), booking_status="confirmed")
        conn.execute(text("UPDATE requests SET consult_mode='video' WHERE id=:id"), dict(id=switched_id))
        inquiry_id = str(uuid4())
        conn.execute(text("""
            INSERT INTO requests(id, org_id, classroom_id, child_id, requester_id, client_request_id, type, title, body,
                                 status, assignee_id)
            VALUES (:id, :org, :room, :child, :parent, :key, 'inquiry', '[TEST] 문의', '[TEST] 문의', 'assigned', :teacher)
        """), dict(id=inquiry_id, org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, parent=seed.PARENT,
                   key=str(uuid4()), teacher=seed.TEACHER))

    items = {i["id"]: i for i in db_client.get(f"{BASE}/requests", headers=auth(seed.PARENT), params={"size": 100}).json()["items"]}
    assert items[in_person_id]["consult_mode"] == "in_person" and items[in_person_id]["consult_start"]
    assert items[video_id]["consult_mode"] == "video" and items[video_id]["consult_start"]
    assert items[cancelled_id]["consult_mode"] == "video" and items[cancelled_id]["consult_start"] is None
    assert items[switched_id]["consult_mode"] == "in_person" and items[switched_id]["consult_start"]
    assert "consult_mode" not in items[inquiry_id]


def test_m028_db_cancelled_and_multi_done_booking_mode(db_client, seeded_db):
    base = datetime.now(KST).replace(minute=0, second=0, microsecond=0) - timedelta(days=5)

    def add_booking(conn, rid, *, start, mode, status, created_at):
        bid = uuid4()
        conn.execute(text("""
            INSERT INTO consultation_bookings(id, org_id, request_id, teacher_id, room_id, period, status,
                                              confirmed_by, mode, video_room, created_at)
            VALUES (:bid, :org, :rid, :teacher, :room, tstzrange(:start, :end, '[)'), :status,
                    :teacher, :mode, :vroom, :created)
        """), dict(bid=bid, org=seed.ORG, rid=rid, teacher=seed.TEACHER, room=seed.ROOM,
                   start=start, end=start + timedelta(minutes=30), status=status, mode=mode,
                   vroom=("v" * 32) if mode == "video" else None, created=created_at))
        return bid

    with seeded_db.begin() as conn:
        # 1) video 신청 -> in_person 확정 -> 취소: 목록은 마지막 취소 예약 방식(in_person)을 보여야 함
        switched_cancel = _insert_consult(conn, "[TEST] 화상 신청 후 대면 확정 취소", status="rejected", mode="in_person",
                                          start=base, booking_status="cancelled")
        conn.execute(text("UPDATE requests SET consult_mode='video' WHERE id=:id"), dict(id=switched_cancel))

        # 2) 방식 미선택 신청 -> in_person 취소 -> video 재예약 취소: 최신 취소 예약(video)
        multi_cancel = _insert_consult(conn, "[TEST] 두 번 취소된 상담", status="rejected", mode="in_person",
                                       start=base, booking_status="cancelled")
        conn.execute(text("UPDATE requests SET consult_mode=NULL WHERE id=:id"), dict(id=multi_cancel))
        add_booking(conn, multi_cancel, start=base + timedelta(hours=3), mode="video",
                    status="cancelled", created_at=base + timedelta(hours=2))

        # 3) 다시 잡기 직후(needs_info): 이전 취소 예약(in_person) 대신 신청 희망 방식(video)
        resched_open = _insert_consult(conn, "[TEST] 다시 잡기 대기 상담", status="needs_info", mode="in_person",
                                       start=base, booking_status="cancelled")
        conn.execute(text("UPDATE requests SET consult_mode='video' WHERE id=:id"), dict(id=resched_open))

        # 4) done 2건: 더 최근 created_at(video)이 결정적으로 선택돼야 함
        multi_done = _insert_consult(conn, "[TEST] 완료 예약 2건 상담", status="completed", mode="in_person",
                                     start=base, booking_status="done")
        later_start = base + timedelta(days=1)
        add_booking(conn, multi_done, start=later_start, mode="video",
                    status="done", created_at=base + timedelta(hours=5))

        # 5) done(in_person) + confirmed(video): confirmed가 최우선
        done_plus_confirmed = _insert_consult(conn, "[TEST] 완료 후 재확정 상담", status="sent_or_booked", mode="in_person",
                                              start=base, booking_status="done")
        confirmed_start = base + timedelta(days=7)
        add_booking(conn, done_plus_confirmed, start=confirmed_start, mode="video",
                    status="confirmed", created_at=base - timedelta(days=2))

    items = {i["id"]: i for i in db_client.get(f"{BASE}/requests", headers=auth(seed.PARENT), params={"size": 100}).json()["items"]}
    assert items[switched_cancel]["consult_mode"] == "in_person" and items[switched_cancel]["consult_start"] is None
    assert items[multi_cancel]["consult_mode"] == "video" and items[multi_cancel]["consult_start"] is None
    assert items[resched_open]["consult_mode"] == "video" and items[resched_open]["consult_start"] is None
    assert items[multi_done]["consult_mode"] == "video"
    assert datetime.fromisoformat(items[multi_done]["consult_start"]) == later_start
    assert items[done_plus_confirmed]["consult_mode"] == "video"
    assert datetime.fromisoformat(items[done_plus_confirmed]["consult_start"]) == confirmed_start


def test_m110_seed_documents_sets_and_backfills_display_title_without_overwriting_rename(db_client, seeded_db):
    with seeded_db.begin() as conn:
        seed_documents(conn)

    def jan_menus():
        docs = db_client.get(f"{BASE}/documents", headers=auth(seed.PARENT), params={"size": 100}).json()["items"]
        return [d for d in docs if d["doc_type"] == "menu" and d["effective_from"] == "2027-01-04"]

    def non_menu_titles():
        with seeded_db.connect() as conn:
            return conn.execute(text("""
                SELECT title, doc_type, display_title FROM documents
                WHERE org_id=:org AND is_virtual=true AND status='active' AND doc_type<>'menu'
                  AND id <> ALL(CAST(:demo_ids AS uuid[]))
            """), dict(org=seed.ORG, demo_ids=[seed.MENU, seed.NOTICE, seed.OLD_NOTICE])).mappings().all()

    def menu_titles():
        with seeded_db.connect() as conn:
            return conn.execute(text("""
                SELECT title, display_title FROM documents
                WHERE org_id=:org AND is_virtual=true AND status='active' AND doc_type='menu'
                  AND id <> ALL(CAST(:demo_ids AS uuid[]))
            """), dict(org=seed.ORG, demo_ids=[seed.MENU, seed.NOTICE, seed.OLD_NOTICE])).mappings().all()

    expected = {
        "1월 오전 간식표 (1/04부터)",
        "1월 1주 점심 식단표·오후 간식 (1/04~1/08)",
        "1월 2주 점심 식단표·오후 간식 (1/11~1/15)",
    }
    first = jan_menus()
    assert {d["display_title"] for d in first} == expected
    assert all(d["title"] == "식단표 · 1/4" for d in first)
    assert all(row["display_title"] for row in menu_titles())
    assert non_menu_titles() and all(row["display_title"] is None for row in non_menu_titles())

    # 하나는 NULL(옛 시드 상태), 하나는 교사가 수동으로 고친 제목으로 두고 재시드한다.
    cleared, renamed = first[0]["id"], first[1]["id"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET display_title=NULL WHERE id=:id"), dict(id=cleared))
        conn.execute(text("UPDATE documents SET display_title='[TEST] 선생님이 바꾼 제목' WHERE id=:id"), dict(id=renamed))
        seed_documents(conn)

    second = {d["id"]: d for d in jan_menus()}
    assert second[cleared]["display_title"] == first[0]["display_title"]
    assert second[renamed]["display_title"] == "[TEST] 선생님이 바꾼 제목"
    assert all(row["display_title"] is None for row in non_menu_titles())


def test_m011_db_notice_review_returns_full_masked_text_and_completes_on_confirm(db_client, seeded_db):
    source = request_source("db")
    review_id = prepare("inquiry", "reply_draft", source=source)
    body = ("[TEST] 오늘 병원 진료 때문에 10시 30분쯤 늦게 등원합니다. 전화 010-1234-5678\n"
            "열은 없고 아침 식사는 집에서 먹이고 보냅니다.")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET type='inquiry', intent='notice', status='awaiting_review', body=:body WHERE id=:id"),
                     dict(body=body, id=source))
        conn.execute(text("UPDATE request_messages SET body=:body WHERE request_id=:id"), dict(body=body, id=source))
        conn.execute(text("UPDATE agent_reviews SET purpose='notice' WHERE id=:id"), dict(id=review_id))

    item, = [r for r in db_client.get(REVIEW_URL, headers=auth(seed.TEACHER)).json()["items"] if r["id"] == str(review_id)]
    assert item["request_preview"] == mask_sensitive(body.split("\n")[0])[:40]
    assert item["request_text"] == mask_sensitive(body)
    assert "010-1234-5678" not in item["request_text"]
    assert "아침 식사는 집에서 먹이고 보냅니다." in item["request_text"]

    done = db_client.post(f"{REVIEW_URL}/{review_id}/decisions", headers=auth(seed.TEACHER),
                          json={"version": item["version"], "action": "confirm"})
    assert done.status_code == 200, done.text
    shown = db_client.get(f"{BASE}/requests/{source}", headers=auth(seed.PARENT)).json()["request"]
    assert (shown["status"], shown["status_label"]) == ("completed", "선생님이 확인했어요")
