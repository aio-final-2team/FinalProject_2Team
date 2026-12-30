"""[TEST] 받은함·요청 목록·원장 현황은 카드가 늘어도 DB에 묻는 횟수가 그대로예요."""

from sqlalchemy import event, text

from app.core.db import get_engine
from app.mock import seed
from app.modules.cards import card_views
from tests.integration.db.test_cards import BASE, auth, create


def _queries(client, path):
    seen = []
    count = lambda *args: seen.append(args[2])  # noqa: E731
    event.listen(get_engine(), "before_cursor_execute", count)
    try:
        response = client.get(BASE + path, headers=auth(seed.DIRECTOR))
    finally:
        event.remove(get_engine(), "before_cursor_execute", count)
    assert response.status_code == 200
    return len(seen), response.json()


def test_inbox_query_count_does_not_grow_with_cards(db_client, seeded_db):
    create(db_client)
    few, before = _queries(db_client, "/cards?size=100")
    few_requests, _ = _queries(db_client, "/requests?size=100")
    few_overview, _ = _queries(db_client, "/overview")
    for _ in range(4):
        create(db_client)
    many, after = _queries(db_client, "/cards?size=100")
    many_requests, _ = _queries(db_client, "/requests?size=100")
    many_overview, _ = _queries(db_client, "/overview")
    assert after["total"] == before["total"] + 4
    assert (many, many_requests, many_overview) == (few, few_requests, few_overview)


def test_inbox_expires_only_due_requests(db_client, seeded_db, monkeypatch):
    rid, _ = create(db_client)
    create(db_client)
    calls, original = [], card_views._expire
    monkeypatch.setattr(card_views, "_expire", lambda connection, req: calls.append(str(req["id"])) or original(connection, req))
    assert db_client.get(BASE + "/cards?size=100", headers=auth(seed.TEACHER)).status_code == 200
    assert calls == []
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE-1 WHERE request_id=:id"), {"id": rid})
    items = db_client.get(BASE + "/cards?size=100", headers=auth(seed.TEACHER)).json()["items"]
    assert calls == [rid]
    # 처리한 뒤의 상태가 같은 응답에 바로 보여요
    assert next(card["status"] for card in items if card["request_id"] == rid) == "pending"


def test_projection_counts_equal_overview_badge_and_selected_pages(db_client, seeded_db):
    """[TEST] 대기·지연·완료 타일은 받은함의 같은 목록을 열고 쪽 수에 숫자가 흔들리지 않아요."""
    rid, cid = create(db_client)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE cards SET due_at=now()-interval '1 hour' WHERE id=:id"), dict(id=cid))
    rid2, cid2 = create(db_client)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE+2 WHERE id=:id"), dict(id=cid2))
        connection.execute(text("UPDATE requests SET status='on_hold' WHERE id=:id"), dict(id=rid2))
    overview = db_client.get(BASE + "/overview", headers=auth(seed.DIRECTOR)).json()
    for queue in ("waiting", "delayed", "done_today"):
        response = db_client.get(BASE + f"/cards?queue={queue}&size=1", headers=auth(seed.DIRECTOR))
        assert response.status_code == 200, response.text
        page = response.json()
        assert overview[queue] == overview["summary"][queue] == page["summary"][queue] == page["total"]
        items = []
        for n in range(1, page["total"] + 1):
            items += db_client.get(BASE + f"/cards?queue={queue}&size=1&page={n}", headers=auth(seed.DIRECTOR)).json()["items"]
        assert len(items) == page["total"]
    # 반이 다른 선생님에게는 원장 집계의 행을 노출하지 않아요.
    other = db_client.get(BASE + "/cards?queue=teacher_now", headers=auth(seed.TEACHER_OTHER)).json()
    assert other["total"] == other["summary"]["teacher_now"] == 0
    teacher = db_client.get(BASE + "/cards?queue=teacher_now&size=1", headers=auth(seed.TEACHER)).json()
    assert teacher["total"] == teacher["summary"]["teacher_now"]
    assert teacher["summary"]["teacher_waiting"] >= 1


def test_completed_request_never_returns_to_open_queues_or_waiting(db_client, seeded_db):
    """[TEST] 오래 남은 미배정·보류 카드가 완료/취소한 요청을 다시 열지 않아요."""
    for status in ("completed", "rejected"):
        rid, cid = create(db_client)
        with seeded_db.begin() as connection:
            connection.execute(text("UPDATE cards SET status='on_hold',assignee_id=NULL,hold_until=CURRENT_DATE+2 WHERE id=:id"), dict(id=cid))
            connection.execute(text("UPDATE requests SET status=:status,closed_at=now() WHERE id=:id"), dict(id=rid, status=status))
        for actor in (seed.DIRECTOR, seed.TEACHER):
            for queue in ("waiting", "delayed", "teacher_now", "teacher_waiting"):
                response = db_client.get(BASE + f"/cards?queue={queue}&size=100", headers=auth(actor))
                assert response.status_code == 200, response.text
                assert all(c["request_id"] != rid for c in response.json()["items"])
            finished = db_client.get(BASE + "/cards?filter=done&size=100", headers=auth(actor)).json()
            assert next(c for c in finished["items"] if c["id"] == cid)["is_closed"] is True
        response = db_client.get(BASE + f"/requests/{rid}", headers=auth(seed.PARENT))
        assert response.status_code == 200, response.text
        assert response.json()["request"]["is_closed"] is True
        assert response.json()["request"]["reply_done"] is True


def test_home_queue_matches_its_server_group_with_urgent_hold_uncertain_followup(db_client, seeded_db, monkeypatch):
    """[TEST] 홈 3건을 누르면 같은 3건만 열리고 긴급·보류·취소는 섞이지 않아요."""
    from app.modules.cards import card_views
    ids = [create(db_client) for _ in range(5)]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET risk_level='urgent',risk_category='child_safety' WHERE id=:id"), dict(id=ids[0][0]))
        connection.execute(text("UPDATE requests SET risk_level='uncertain' WHERE id=:id"), dict(id=ids[1][0]))
        connection.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE+2 WHERE id=:id"), dict(id=ids[2][1]))
        connection.execute(text("UPDATE requests SET status='on_hold' WHERE id=:id"), dict(id=ids[2][0]))
        connection.execute(text("UPDATE cards SET status='done',closed_at=now() WHERE id=:id"), dict(id=ids[3][1]))
        connection.execute(text("UPDATE requests SET type='inquiry',status='sent_or_booked' WHERE id=:id"), dict(id=ids[3][0]))
    # 검토 읽기의 권한 결정 결과를 고정하고 projection/실제 직렬화/쪽 나누기를 확인한다.
    monkeypatch.setattr(card_views, "_staff_reviews", lambda conn, user, requests: [dict(allowed_actions=["create_followup"],
        target=dict(source_kind="request", source_id=ids[3][0], card_id=None))])
    all_rows = db_client.get(BASE + "/cards?queue=teacher_now&size=100", headers=auth(seed.TEACHER)).json()["items"]
    for group in ("ask", "send"):
        page = db_client.get(BASE + f"/cards?queue=teacher_{group}&size=1", headers=auth(seed.TEACHER))
        assert page.status_code == 200, page.text
        expected = {r["id"] for r in all_rows if r["home_tab"] == group}
        assert page.json()["total"] == len(expected)
        items = [r for n in range(1, len(expected)+1) for r in db_client.get(
            BASE+f"/cards?queue=teacher_{group}&size=1&page={n}", headers=auth(seed.TEACHER)).json()["items"]]
        assert {r["id"] for r in items} == expected
    assert next(r for r in all_rows if r["id"] == ids[0][1])["home_tab"] is None
    assert next(r for r in all_rows if r["id"] == ids[1][1])["home_tab"] == "ask"
    assert next(r for r in all_rows if r["id"] == ids[3][1])["home_tab"] == "ask"


def test_uncertain_report_banner_count_opens_the_same_report_queue(db_client, seeded_db):
    rid,cid = create(db_client)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET status='escalated',risk_level='uncertain' WHERE id=:id"),dict(id=rid))
        conn.execute(text("UPDATE cards SET kind='director_report' WHERE id=:id"),dict(id=cid))
    summary = db_client.get(BASE+"/overview",headers=auth(seed.DIRECTOR)).json()["summary"]
    page = db_client.get(BASE+"/cards?queue=reports",headers=auth(seed.DIRECTOR)).json()
    assert summary["reports"] == page["summary"]["reports"] == page["total"] == 1
    assert page["items"][0]["id"] == cid


def test_cancelled_consultations_do_not_add_label_queries_before_pagination(db_client, seeded_db):
    counts=[]
    for extra in (1,24,75):
        with seeded_db.begin() as conn:
            conn.execute(text("""
                WITH made AS (
                  INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,status,closed_at)
                  SELECT :org,:room,:child,:parent,gen_random_uuid()::text,'consultation','[TEST] 취소','rejected',now()
                  FROM generate_series(1,:n) RETURNING org_id,id)
                INSERT INTO cards(org_id,request_id,kind,status,assignee_id,closed_at)
                SELECT org_id,id,'consult_slots','rejected',:teacher,now() FROM made
            """),dict(org=seed.ORG,room=seed.CLASS_STAR,child=seed.CHILD,parent=seed.PARENT,teacher=seed.TEACHER,n=extra))
        overview_count,_ = _queries(db_client,"/overview")
        list_count,page = _queries(db_client,"/cards?filter=done&size=1")
        assert len(page["items"]) == 1
        counts.append((overview_count,list_count))
    assert counts[0] == counts[1] == counts[2], counts


def test_card_projection_does_not_read_or_audit_unrelated_private_preparation(db_client, seeded_db, monkeypatch):
    from uuid import UUID
    from app.modules.consultations import preparation
    from app.modules.orchestration import review_actions
    from tests.integration.db.test_a_reviews import assign
    rid,_ = create(db_client,"inquiry")
    with seeded_db.begin() as conn:
        did = assign(conn,work="consult_prep",source="request",key=UUID(rid))
        conn.execute(text("UPDATE agent_dispatch SET status='done' WHERE id=:id"),dict(id=did))
        conn.execute(text("""
            INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,child_id,role,
                                      assignee_id,kind,purpose,status,payload)
            SELECT org_id,id,incident_id,input_version,seq,classroom_id,child_id,role,teacher_id,
                   'director_report','consult_prep','pending','{}'::jsonb FROM agent_dispatch WHERE id=:id
        """),dict(id=did))
    seen=[]
    original=review_actions._current_target
    def target(conn,row,**kw):
        seen.append(row["work_type"])
        return original(conn,row,**kw)
    monkeypatch.setattr(review_actions,"_current_target",target)
    monkeypatch.setattr(preparation,"private_memo",lambda *args,**kw: (_ for _ in ()).throw(AssertionError("개인 준비 열람")))
    monkeypatch.setattr(review_actions.missing_fields,"with_preparation_fields",lambda *args: (_ for _ in ()).throw(AssertionError("준비 필드 조립")))
    response=db_client.get(BASE+"/cards?queue=teacher_now&size=1",headers=auth(seed.TEACHER))
    assert response.status_code==200,response.text
    assert "consult_prep" not in seen


def test_bulk_bucket_reads_match_single_helpers_and_keep_query_count_flat(db_client, seeded_db):
    """[TEST] 재예약·확정후 회신·부분문의가 1/25/100건이어도 집계 조회 수와 단건 판정이 같아요."""
    from uuid import uuid4
    from app.modules.cards import commands
    from app.modules.requests import ports
    counts=[]
    positive=[]
    for extra in (1,24,75):
        with seeded_db.begin() as conn:
            values=[dict(id=uuid4(),card=uuid4(),org=seed.ORG,room=seed.CLASS_STAR,child=seed.CHILD,
                         parent=seed.PARENT,teacher=seed.TEACHER,kind=kind,status=status,
                         card_status="done" if kind=="inquiry" else "pending")
                    for _ in range(extra) for kind,status in (("consultation","needs_info"),("consultation","sent_or_booked"),("inquiry","sent_or_booked"))]
            conn.execute(text("""
                INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body,status)
                VALUES (:id,:org,:room,:child,:parent,CAST(:id AS text),:kind,'[TEST] bulk',:status)
            """),values)
            conn.execute(text("""
                INSERT INTO cards(id,org_id,request_id,kind,status,assignee_id,draft,closed_at)
                VALUES (:card,:org,:id,'reply_draft',:card_status,:teacher,jsonb_build_object('partial',true),
                        CASE WHEN :card_status='done' THEN now() END)
            """),values)
            partials=[v for v in values if v["kind"]=="inquiry"]
            for _ in range(2):
                conn.execute(text("""INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body)
                    VALUES (:org,:id,'user',:parent,'[TEST] 이어 쓴 글')"""),partials)
            for row in conn.execute(text("""SELECT request_id,min(id) AS first FROM request_messages
                WHERE request_id=ANY(CAST(:ids AS uuid[])) GROUP BY request_id"""),dict(ids=[str(v["id"]) for v in partials])):
                did=conn.scalar(text("""INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,classroom_id,teacher_id,child_id,trace_id)
                    VALUES (:org,:id,:first,0,'inquiry','reply','request',CAST(:id AS text),:room,:teacher,:child,'[TEST]') RETURNING id"""),
                    dict(org=seed.ORG,id=row.request_id,first=row.first,room=seed.CLASS_STAR,teacher=seed.TEACHER,child=seed.CHILD))
                cid=next(v["card"] for v in partials if v["id"]==row.request_id)
                conn.execute(text("""INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,child_id,role,assignee_id,kind,purpose,status,card_id)
                    SELECT org_id,id,incident_id,input_version,seq,classroom_id,child_id,role,teacher_id,'reply_draft','reply','done',:card FROM agent_dispatch WHERE id=:id"""),dict(card=cid,id=did))
            waiting=next(v for v in values if v["kind"]=="consultation" and v["status"]=="needs_info")
            slot_card=uuid4()
            conn.execute(text("""INSERT INTO cards(id,org_id,request_id,kind,status,assignee_id)
                VALUES (:id,:org,:request,'consult_slots','pending',:teacher)"""),
                dict(id=slot_card,org=seed.ORG,request=waiting["id"],teacher=seed.TEACHER))
            slot=conn.scalar(text("""INSERT INTO consultation_slots(org_id,card_id,teacher_id,room_id,period,rank,status)
                VALUES (:org,:card,:teacher,:room,tstzrange(now()+interval '2 days',now()+interval '2 days 30 minutes','[)'),1,'discarded') RETURNING id"""),
                dict(org=seed.ORG,card=slot_card,teacher=seed.TEACHER,room=seed.ROOM))
            conn.execute(text("""INSERT INTO consultation_bookings(org_id,request_id,slot_id,teacher_id,room_id,period,status,confirmed_by,created_at)
                SELECT org_id,:request,id,teacher_id,room_id,period,'cancelled',:teacher,now()-interval '1 day'
                FROM consultation_slots WHERE id=:slot"""),dict(request=waiting["id"],teacher=seed.TEACHER,slot=slot))
            positive.append(str(waiting["card"]))
        query_count,_=_queries(db_client,"/overview")
        counts.append(query_count)
        with seeded_db.connect() as conn:
            cards=[dict(r) for r in conn.execute(text("SELECT * FROM cards ORDER BY id")).mappings()]
            reqs=ports.get_requests(conn,seed.ORG,{c["request_id"] for c in cards})
            booked=commands.after_booking_many(conn,seed.ORG,cards,reqs)
            partials=[c for c in cards if reqs[c["request_id"]]["type"]=="inquiry"]
            passed=commands.passed_over_many(conn,seed.ORG,partials)
            assert all(booked[cid] is True for cid in positive)
            assert all(booked.get(str(c["id"]),False)==commands.after_booking(conn,c,reqs[c["request_id"]]) for c in cards)
            assert all(passed[str(c["id"])]==commands.passed_over(conn,c) for c in partials)
        first=db_client.get(BASE+"/cards?queue=teacher_now&size=100",headers=auth(seed.TEACHER)).json()
        shown=list(first["items"])
        for page in range(2,(first["total"]+99)//100+1):
            shown+=db_client.get(BASE+f"/cards?queue=teacher_now&size=100&page={page}",headers=auth(seed.TEACHER)).json()["items"]
        assert set(positive)<={r["id"] for r in shown}
    assert counts[0]==counts[1]==counts[2],counts
