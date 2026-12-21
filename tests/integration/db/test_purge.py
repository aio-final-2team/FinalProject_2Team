"""[TEST] 퇴소한 아이와 서비스를 그만둔 원의 삭제 범위를 확인해요."""

from db.seeds.pii import seed_event_query
from db.seeds.pii import seed_text


import json
from dataclasses import replace
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text

from app.core.field_crypto import encrypt
from app.core.pii_fields import write_row
from app.core import class_photos as rules, media
from app.maintenance import after_restore, purge_org, purge_withdrawn, withdraw_child
from app.mock import seed

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')


def test_purge_foreign_keys(seeded_db):
    expected = {
        "children": "ai_eval_scores ai_runs agent_dispatch agent_reviews bus_run_alerts bus_stop_children child_guardians "
                    "class_photo_faces daily_notes daily_records "
                    "face_gallery feed_photo_children growth_videos invites join_requests memories requests",
        "requests": "agent_dispatch.followup_request_id cards consultation_bookings events notifications "
                    "request_messages requests.previous_request_id",
        "cards": "agent_reviews approvals card_evidence consultation_slots events memories.source_card_id "
                 "notifications saved_answers.source_card_id",
        "daily_notes": "agent_reviews daily_note_revisions.note_id daily_note_sent_versions.note_id events requests.source_note_id",
        "consultation_bookings": "consultation_notes",
        "consultation_notes": "agent_reviews",
    }
    fields = {"children": "child_id", "requests": "request_id", "cards": "card_id",
              "daily_notes": "daily_note_id", "consultation_bookings": "booking_id",
              "consultation_notes": "consultation_note_id"}
    keys = []
    for parent, children in expected.items():
        for child in children.split():
            table, _, field = child.partition(".")
            field = field or fields[parent]
            action = " ON DELETE CASCADE" if table in ("card_evidence", "consultation_slots", "daily_note_revisions", "daily_note_sent_versions") else ""
            if table == "agent_reviews" and parent in ("cards", "daily_notes", "consultation_notes"):
                action = f" ON DELETE SET NULL ({field})"
            keys.append((table, f"FOREIGN KEY ({field}, org_id) REFERENCES {parent}(id, org_id){action}"))
    with seeded_db.connect() as c:
        actual = c.execute(text("""
            SELECT conrelid::regclass::text,pg_get_constraintdef(oid) FROM pg_constraint
            WHERE contype='f' AND confrelid::regclass::text=ANY(:parents)
        """), {"parents": list(expected)}).all()
        assert sorted(actual) == sorted(keys)


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return tmp_path


def records(c, files):
    """같은 반 두 아이에게 같은 종류의 기록을 남겨요. 알림장 입력과 사진은 함께 써요."""
    ids = [uuid4(), uuid4()]
    k = dict(org=seed.ORG, teacher=seed.TEACHER, parent=seed.PARENT, room=seed.ROOM, classroom=seed.CLASS_STAR,
             photo=seed.demo_id("f04"), route=seed.BUS_ROUTE, stop=seed.BUS_STOPS[0]["id"],
             memos=json.dumps([{"child_id": str(i), "memo": "[TEST] 메모"} for i in ids]),
             items=json.dumps([{"title": "[TEST] 활동", "photo_ids": [str(seed.demo_id("f04"))]}]))

    k["face_embedding"] = rules.seal_embedding(bytes(2048), table="class_photo_faces")
    k["gallery_embedding"] = rules.seal_embedding(bytes(2048), table="face_gallery")

    def sql(query, **writes):
        return c.execute(seed_text(c, query, writes=writes),
                         {**k, "account_name": encrypt("[TEST] 가입", field="accounts.display_name"),
                          "child_name": encrypt("[TEST] 아이", field="children.display_name"),
                          "empty": "", "body": "[TEST] 상담", "reply_text": "[TEST] 답장",
                          "message": "[TEST] 대화", "label": "[TEST]", "record": "[TEST] 관찰", "question": "[TEST]", "answer": "[TEST] 승인"})

    k["input"] = c.execute(seed_text(c, """INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,child_memos,activity_items,activities,supplies)
        VALUES (:org,:classroom,current_date,:teacher,CAST(:memos AS jsonb),CAST(:items AS jsonb),:activities,:supplies) RETURNING id""",
        writes={'memos': 'daily_note_inputs.child_memos', 'items': 'daily_note_inputs.activity_items',
                'activities': 'daily_note_inputs.activities', 'supplies': 'daily_note_inputs.supplies'}),
        dict(k, activities='', supplies='')).scalar()
    k["run"] = sql("""INSERT INTO bus_runs(org_id,route_id,direction,teacher_id)
        VALUES (:org,:route,'inbound',:teacher) RETURNING id""").scalar()
    k["account"] = sql("""INSERT INTO accounts(display_name,is_active) VALUES (:account_name,false) RETURNING id""").scalar()
    children = []
    for child in ids:
        k.update(child=child, audio=f"consultations/{child}.wav", video=f"videos/{child}.mp4",
                 profile=f"profiles/{child}.jpg")
        for key in ("audio", "video", "profile"):
            path = files / k[key]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"[TEST]")
        sql("""INSERT INTO children(id,org_id,classroom_id,display_name,profile_photo_path)
            VALUES (:child,:org,:classroom,:child_name,:profile)""")
        sql("""INSERT INTO child_guardians(org_id,child_id,user_id,relation)
            VALUES (:org,:child,:parent,'mother')""")
        k["note"] = sql("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date)
            VALUES (:org,:input,:child,current_date) RETURNING id""").scalar()
        k["req"] = sql("""INSERT INTO requests(org_id,child_id,requester_id,client_request_id,type,body,title)
            VALUES (:org,:child,:parent,gen_random_uuid(),'consultation',:body,:empty) RETURNING id""",
            body='requests.body', empty='requests.title').scalar()
        k["reply"] = sql("""INSERT INTO requests(org_id,source_note_id,requester_id,client_request_id,type,body,title)
            VALUES (:org,:note,:parent,gen_random_uuid(),'inquiry',:reply_text,:empty) RETURNING id""",
            reply_text='requests.body', empty='requests.title').scalar()
        sql("""INSERT INTO request_messages(org_id,request_id,sender_type,body)
            VALUES (:org,:req,'system',:message)""", message='request_messages.body')
        k["card"] = sql("""INSERT INTO cards(org_id,request_id,kind)
            VALUES (:org,:req,'consult_slots') RETURNING id""").scalar()
        sql("""INSERT INTO approvals(org_id,card_id,card_version,decided_by,decision)
            VALUES (:org,:card,1,:teacher,'approve')""")
        sql("""INSERT INTO card_evidence(org_id,card_id,chunk_id,rank)
            SELECT :org,:card,id,1 FROM document_chunks WHERE org_id=:org LIMIT 1""")
        sql("""INSERT INTO memories(org_id,owner_id,kind,content,child_id,source_card_id)
            VALUES (:org,:teacher,'care_note',:empty,:child,NULL),(:org,:teacher,'tone',:empty,NULL,:card)""",
            empty='memories.content')
        k["answer"] = sql("""INSERT INTO saved_answers(org_id,question,question_embedding,embedding_model,
            answer,source_card_id,approved_by) VALUES (:org,:question,array_fill(1.0,ARRAY[1024])::vector,
            '[TEST]',:answer,:card,:teacher) RETURNING id""", question='saved_answers.question', answer='saved_answers.answer').scalar()
        sql("""INSERT INTO notifications(org_id,recipient_id,request_id,card_id,subject_type,subject_id,kind,title,dedupe_key)
            VALUES (:org,:teacher,:req,NULL,NULL,NULL,'new_card',:label,gen_random_uuid()),
                   (:org,:teacher,NULL,:card,NULL,NULL,'new_card',:label,gen_random_uuid()),
                   (:org,:parent,NULL,NULL,'daily_note',:note,'note_sent',:label,gen_random_uuid())""",
            label='notifications.title')
        k["event"] = sql("""INSERT INTO events(org_id,request_id,card_id,daily_note_id,actor_type,action)
            VALUES (:org,:req,:card,:note,'system','created') RETURNING id""").scalar()
        k["slot"] = sql("""INSERT INTO consultation_slots(org_id,card_id,teacher_id,room_id,period,rank)
            VALUES (:org,:card,:teacher,:room,tstzrange(now(),now()+interval '1 hour'),1) RETURNING id""").scalar()
        k["booking"] = sql("""INSERT INTO consultation_bookings(org_id,request_id,slot_id,teacher_id,room_id,
            period,status,confirmed_by) VALUES (:org,:req,:slot,:teacher,:room,
            tstzrange(now(),now()+interval '1 hour'),'done',:teacher) RETURNING id""").scalar()
        sql("""INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path)
            VALUES (:org,:booking,:teacher,:audio)""")
        sql("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:classroom,:child,current_date,:record,:teacher)""", record='daily_records.body')
        sql("INSERT INTO feed_photo_children(org_id,photo_id,child_id) VALUES (:org,:photo,:child)")
        k["face"] = sql("""INSERT INTO class_photo_faces(org_id,feed_photo_id,box,det,decision,child_id,embedding)
            VALUES (:org,:photo,'[0,0,1,1]',1,'auto',:child,:face_embedding) RETURNING id""").scalar()
        sql("""INSERT INTO face_gallery(org_id,child_id,embedding,source)
            VALUES (:org,:child,:gallery_embedding,'profile')""")
        sql("""INSERT INTO growth_videos(org_id,child_id,requester_id,status,photo_ids,storage_path)
            VALUES (:org,:child,:parent,'done',ARRAY[gen_random_uuid(),gen_random_uuid(),gen_random_uuid()],:video)""")
        sql("""INSERT INTO bus_stop_children(org_id,child_id,direction,stop_id) VALUES (:org,:child,'inbound',:stop)""")
        sql("INSERT INTO bus_run_alerts(org_id,child_id,run_id) VALUES (:org,:child,:run)")
        k.update(write_row({"phone": "01012340000"}, "invites"))
        k["invite"] = sql("""INSERT INTO invites(org_id,kind,phone,phone_index,child_id,relation,code_hash,expires_at,created_by)
            VALUES (:org,'guardian',:phone,:phone_index,:child,'mother',gen_random_uuid(),now(),:teacher) RETURNING id""").scalar()
        sql("""INSERT INTO join_requests(org_id,invite_id,account_id,child_id,relation)
            VALUES (:org,:invite,:account,:child,'mother')""")
        children.append(k.copy())
    return children


def snapshot(c, org):
    return {t: sorted(c.scalars(text(f"SELECT to_jsonb(r)::text FROM {t} r WHERE org_id=:org"), {"org": org}))
            for t in purge_org.DELETE_ORDER}


def agent_records(c, old):
    key = dict(old, direct=uuid4(), linked=uuid4(), batch=uuid4(), event_work=uuid4())
    c.execute(text("""
        INSERT INTO agent_dispatch(id,org_id,incident_id,input_version,seq,work_type,role,source_kind,
                                   source_id,classroom_id,child_id,followup_request_id,trace_id) VALUES
        (:direct,:org,:req,1,1,'consultation','schedule','request',:req,:classroom,:child,NULL,'[TEST]'),
        (:linked,:org,:req,1,2,'inquiry','reply','request',:req,:classroom,NULL,:reply,'[TEST]'),
        (:batch,:org,:input,1,1,'daily_note','note','daily_note_input',:input,:classroom,NULL,NULL,'[TEST]'),
        (:event_work,:org,gen_random_uuid(),1,1,'event_check','schedule','event','trip',:classroom,NULL,NULL,'[TEST]')
    """), key)
    c.execute(seed_text(c, """INSERT INTO agent_holds(org_id,dispatch_id,code,reason) VALUES
        (:org,:direct,'H2',:_pii_reason),(:org,:linked,'H3',:_pii_reason)""", writes={'_pii_reason': 'agent_holds.reason'}, defaults={'_pii_reason': '[TEST]'}), key)
    c.execute(text("""
        INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,child_id,
                                  role,kind,purpose,card_id,daily_note_id) VALUES
        (:org,:direct,:req,1,1,:classroom,:child,'schedule','consult_slots','slots',:card,NULL),
        (:org,:linked,:req,1,2,:classroom,NULL,'reply','reply_draft','reply',NULL,NULL),
        (:org,:batch,:input,1,1,:classroom,:child,'note','daily_note','draft',NULL,:note)
    """), key)
    from app.core.field_crypto import blind_index
    key.update(event="trip", event_index=blind_index("trip", field="event_checks.event_key", normalize=lambda v:v))
    c.execute(seed_text(c, """INSERT INTO event_checks(org_id,dispatch_id,classroom_id,event_key,event_key_index,facts,conflicts,source_version)
        VALUES (:org,:event_work,:classroom,:event,:event_index,CAST(:_pii_facts AS jsonb),CAST(:_pii_conflicts AS jsonb),1)""", writes={"event": 'event_checks.event_key', '_pii_facts': 'event_checks.facts', '_pii_conflicts': 'event_checks.conflicts'}, defaults={'_pii_facts': '[]', '_pii_conflicts': '[]'}), key)
    return key


def test_purge_withdrawn_agent_records(files, seeded_db):
    with seeded_db.begin() as c:
        old, _ = records(c, files)
        key = agent_records(c, old)
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:child"), key)
        plan = purge_withdrawn.plan(c, old["child"])
        assert plan["agent_holds"] == plan["agent_dispatch"] == 2
        assert plan["agent_reviews"] == 3 and plan["event_checks"] == 0
    assert purge_withdrawn.purge_due() == 1
    with seeded_db.connect() as c:
        assert not c.scalar(text("SELECT id FROM children WHERE id=:child"), key)
        assert not c.scalar(text("SELECT id FROM agent_holds WHERE org_id=:org"), key)
        assert not c.scalar(text("SELECT id FROM agent_reviews WHERE org_id=:org"), key)
        assert set(c.scalars(text("SELECT id FROM agent_dispatch WHERE org_id=:org"), key)) == {
            key["batch"], key["event_work"]}
        assert c.scalars(text("SELECT dispatch_id FROM event_checks WHERE org_id=:org"), key).all() == [key["event_work"]]


def test_purge_org_agent_records(files, seeded_db):
    with seeded_db.begin() as c:
        old, _ = records(c, files)
        agent_records(c, old)
    preview = purge_org.purge(seed.ORG)["counts"]
    assert purge_org.purge(seed.ORG, apply=True)["counts"] == preview
    with seeded_db.connect() as c:
        for table in ("agent_holds", "agent_reviews", "event_checks", "agent_dispatch"):
            assert preview[table] > 0
            assert not c.scalar(text(f"SELECT count(*) FROM {table} WHERE org_id=:org"), old)


def test_purge_one_of_two_children(files, seeded_db, capsys, alembic_config):
    with seeded_db.begin() as c:
        old, keep = records(c, files)
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:child"), old)
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '364 days' WHERE id=:child"), keep)
        c.execute(text("UPDATE requests SET previous_request_id=:reply WHERE id=:other"),
                  dict(old, other=keep["req"]))
        c.execute(text("UPDATE events SET card_id=:other WHERE id=:event"), dict(old, other=keep["card"]))
        face = c.scalar(text("""INSERT INTO class_photo_faces(org_id,feed_photo_id,box,det,decision,candidates)
            VALUES (:org,:photo,'[0,0,1,1]',1,'ambiguous',CAST(:memos AS jsonb)) RETURNING id"""), old)
        last = c.scalar(text("""INSERT INTO class_photo_faces(org_id,feed_photo_id,box,det,decision,candidates,embedding)
            VALUES (:org,:photo,'[0,0,1,1]',1,'ambiguous',CAST(:only AS jsonb),:face_embedding)
            RETURNING id"""), dict(old, only=json.dumps([{"child_id": str(old["child"])}]),
                                      face_embedding=rules.seal_embedding(bytes(2048), table="class_photo_faces")))
        before = snapshot(c, seed.ORG)
        assert purge_withdrawn.due(c, c.scalar(text("SELECT now()"))) == [old["child"]]
        plan = purge_withdrawn.plan(c, old["child"])
        assert plan["requests"] == plan["memories"] == 2 and plan["notifications"] == 3
        assert {t for t, n in plan.items() if not n} == {
            "class_photo_faces", "class_photos", "agent_holds", "agent_reviews", "event_checks", "agent_dispatch",
            "ai_runs", "ai_eval_scores", "daily_note_sent_versions"}

    for child in (keep["child"], seed.CHILD):
        with pytest.raises(SystemExit) as error:
            purge_withdrawn.main([str(child), "--apply"])
        assert error.value.code
    purge_withdrawn.main([])
    assert json.loads(capsys.readouterr().out) == {str(old["child"]): plan}
    with seeded_db.connect() as c:
        assert snapshot(c, seed.ORG) == before
    assert purge_withdrawn.purge_due() == 1
    assert purge_withdrawn.purge_due() == 0
    for key in ("audio", "video", "profile"):
        assert not (files / old[key]).exists() and (files / keep[key]).read_bytes() == b"[TEST]"
    with seeded_db.connect() as c:
        after = snapshot(c, seed.ORG)
        assert len(after["events"]) == len(before["events"]) + 1
        assert c.execute(text("""SELECT request_id,card_id,daily_note_id FROM events WHERE id=:event"""),
                         old).one() == (None, keep["card"], None)
        assert c.execute(text("""SELECT request_id,card_id,daily_note_id FROM events WHERE id=:event"""),
                         keep).one() == (keep["req"], keep["card"], keep["note"])
        assert c.execute(seed_event_query(c, """SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='child_records_purged'""")).one() == (
            {"child_id": str(old["child"]), "deleted": plan, "due": plan, "remaining": dict.fromkeys(plan, 0)},)
        assert c.execute(seed_text(c, "SELECT answer,source_card_id FROM saved_answers WHERE id=:answer", reads=('saved_answers.answer',)),
                         old).one() == ("[TEST] 승인", None)
        assert c.scalar(text("SELECT source_card_id FROM saved_answers WHERE id=:answer"), keep) == keep["card"]
        assert c.execute(text("SELECT previous_request_id FROM requests WHERE id=:req"), keep).one() == (None,)
        assert not c.scalar(text("SELECT count(*) FROM requests WHERE id=:reply"), old)
        assert c.execute(text("SELECT child_id,embedding FROM class_photo_faces WHERE id=:face"), old).one() == (None, None)
        assert c.scalar(text("SELECT child_id FROM class_photo_faces WHERE id=:face"), keep) == keep["child"]
        assert c.execute(text("SELECT candidates,embedding FROM class_photo_faces WHERE id=:id"),
                         {"id": last}).one() == ([], None)
        remaining = json.loads(old["memos"])[1:]
        assert c.scalar(text("SELECT candidates FROM class_photo_faces WHERE id=:id"), {"id": face}) == remaining
        assert c.execute(seed_text(c, "SELECT child_memos,activity_items FROM daily_note_inputs WHERE id=:input", reads=('daily_note_inputs.child_memos', 'daily_note_inputs.activity_items')),
                         old).one() == (remaining, json.loads(old["items"]))
        assert purge_withdrawn.plan(c, keep["child"]) == plan
        for table in ("daily_notes", "requests", "request_messages", "cards", "approvals", "card_evidence",
                      "consultation_slots", "consultation_bookings", "consultation_notes", "memories",
                      "notifications", "daily_records", "feed_photo_children", "face_gallery", "growth_videos",
                      "bus_stop_children", "bus_run_alerts", "invites", "join_requests", "child_guardians", "children"):
            assert len(before[table]) - len(after[table]) == plan[table]
            if table != "requests":
                assert set(after[table]) <= set(before[table])
        assert after["feed_photos"] == before["feed_photos"]
        assert c.scalar(text("SELECT count(*) FROM children WHERE id=:id"), {"id": seed.CHILD}) == 1

    # 삭제 뒤 판을 되돌려도 출처가 사라진 승인 답은 남아요.
    command.downgrade(alembic_config, "0034")
    with seeded_db.connect() as c:
        assert c.execute(seed_text(c, "SELECT answer,source_card_id FROM saved_answers WHERE id=:answer", reads=('saved_answers.answer',)),
                         old).one() == ("[TEST] 승인", None)
    command.upgrade(alembic_config, "head")


def test_failure_is_local_and_cutoff_is_inclusive(files, seeded_db, monkeypatch, caplog):
    with seeded_db.begin() as c:
        old, keep = records(c, files)
        now = c.scalar(text("SELECT now()"))
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '365 days' WHERE id IN (:a,:b)"),
                  {"a": old["child"], "b": keep["child"]})
        first, second = purge_withdrawn.due(c, now)
    original = purge_withdrawn.run

    def fail_first(connection, child_id):
        result = original(connection, child_id)
        if child_id == first:
            raise ValueError("[TEST] 비공개 글")
        return result

    monkeypatch.setattr(purge_withdrawn, "run", fail_first)
    assert purge_withdrawn.purge_due() == 1
    assert "비공개 글" not in caplog.text
    with seeded_db.connect() as c:
        assert purge_withdrawn.due(c, now) == [first]
    assert (files / f"videos/{first}.mp4").exists() and not (files / f"videos/{second}.mp4").exists()
    monkeypatch.setattr(purge_withdrawn, "run", original)
    purge_withdrawn.main([str(first), "--apply"])
    assert not (files / f"videos/{first}.mp4").exists()


def test_purge_org_only_removes_its_rows_files_and_exclusive_accounts(files, seeded_db, capsys, caplog):
    with seeded_db.begin() as c:
        old, keep = records(c, files)
        other = c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 이웃 원') RETURNING id"))
        shared = c.scalar(text('INSERT INTO accounts(display_name,is_active) VALUES (:_pii_name,false) RETURNING id'), {'_pii_name': encrypt('[TEST] 두 원', field='accounts.display_name')})
        c.execute(text("""INSERT INTO users(org_id,role,display_name,account_id)
            VALUES (:other,'parent',:_pii_name,:shared),(:org,'parent',:_pii_name,:shared)"""), {**(dict(old, other=other, shared=shared)), '_pii_name': encrypt('[TEST] 보호자', field='users.display_name')})
        c.execute(text("""INSERT INTO meal_photos(org_id,meal_date,main_dish,storage_path,media_type,size_bytes)
            VALUES (:other,current_date,'[TEST] 점심','other.jpg','image/jpeg',1)"""), {"other": other})
        (files / "other.jpg").write_bytes(b"[TEST]")
        c.execute(text("""INSERT INTO class_photos(org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,
            size_bytes,sha256) VALUES (:org,:classroom,:teacher,current_date,'class.jpg','image/jpeg',1,repeat('a',64))"""), old)
        (files / "class.jpg").write_bytes(b"[TEST]")
        meetup = c.scalar(seed_text(c, """INSERT INTO class_meetups(org_id,classroom_id,organizer_id,title,place)
            VALUES (:org,:classroom,:parent,:_pii_title,:_pii_place) RETURNING id""", writes={'_pii_title': 'class_meetups.title', '_pii_place': 'class_meetups.place'}, defaults={'_pii_title': '[TEST] 모임', '_pii_place': '[TEST] 공원'}), old)
        slot = c.scalar(text("""INSERT INTO class_meetup_slots(org_id,meetup_id,start_at,end_at)
            VALUES (:org,:meetup,now(),now()+interval '1 hour') RETURNING id"""), dict(old, meetup=meetup))
        c.execute(text("UPDATE class_meetups SET status='fixed',fixed_slot_id=:slot WHERE id=:meetup"),
                  {"slot": slot, "meetup": meetup})
        before, neighbor = snapshot(c, seed.ORG), snapshot(c, other)
        paths = {json.loads(row)[field] for table, field in (
            ("feed_photos", "storage_path"), ("class_photos", "storage_path"), ("meal_photos", "storage_path"),
            ("children", "profile_photo_path"), ("growth_videos", "storage_path"), ("consultation_notes", "audio_path"))
            for row in before[table] if json.loads(row)[field]}
    purge_org.main([str(seed.ORG)])
    preview = json.loads(capsys.readouterr().out)
    assert preview["files"] == len(paths) and preview["counts"]["accounts"] == 1
    assert all((files / name).exists() for name in paths)
    with seeded_db.connect() as c:
        assert snapshot(c, seed.ORG) == before
    with caplog.at_level("INFO"):
        purge_org.main([str(seed.ORG), "--apply"])
    result = json.loads(capsys.readouterr().out)
    assert result["counts"] == preview["counts"] and result["at"] and str(seed.ORG) in caplog.text
    assert "[TEST] 아이" not in caplog.text and "class.jpg" not in caplog.text
    with seeded_db.connect() as c:
        assert not c.scalar(text("SELECT count(*) FROM organizations WHERE id=:org"), old)
        assert not any(snapshot(c, seed.ORG).values())
        assert snapshot(c, other) == neighbor
        assert list(c.scalars(text("SELECT id FROM accounts WHERE id IN (:shared,:account)"),
                              dict(old, shared=shared))) == [shared]
    assert all(not (files / name).exists() for name in paths)
    assert (files / "other.jpg").read_bytes() == b"[TEST]"


@pytest.mark.parametrize("mode", ["worker", "api"])
def test_periodic_step_purges_even_without_related_rows(files, seeded_db, mode, monkeypatch):
    from app import worker
    from app.core import jobs
    with seeded_db.begin() as c:
        child = c.scalar(text("""INSERT INTO children(org_id,classroom_id,display_name,withdrawn_at)
            VALUES (:org,:room,:_pii_name,now()-interval '366 days') RETURNING id"""), {**({"org": seed.ORG, "room": seed.CLASS_STAR}), '_pii_name': encrypt('[TEST] 퇴소', field='children.display_name')})
    if mode == "worker":
        monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
        monkeypatch.setattr(jobs, "publish", lambda *args: None)
        worker.sweep()
    else:
        jobs.run_api_maintenance()
    with seeded_db.connect() as c:
        assert not c.scalar(text("SELECT count(*) FROM children WHERE id=:id"), {"id": child})
        assert c.scalar(text("SELECT count(*) FROM events WHERE action='child_records_purged'")) == 1


def test_restore_reapplies_org_purge(seeded_db):
    key = {"org": uuid4()}
    with seeded_db.begin() as c:
        since = c.scalar(text("SELECT now()"))
        neighbor = snapshot(c, seed.ORG)
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:org,'[TEST] 종료')"), key)
    assert purge_org.purge(key["org"])["counts"]["organizations"] == 1
    with seeded_db.connect() as c:
        assert not after_restore.export(c, since)["orgs_purged"]
    result = purge_org.purge(key["org"], apply=True)
    with seeded_db.begin() as c:
        data = json.loads(json.dumps(after_restore.export(c, since), default=str))
        assert data["orgs_purged"][0]["counts"] == result["counts"]
        c.execute(text("DELETE FROM purged_orgs WHERE org_id=:org"), key)
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:org,'[TEST] 복원')"), key)
        c.execute(text("INSERT INTO classrooms(org_id,name,school_year) VALUES (:org,'[TEST] 별',2026)"), key)
        assert after_restore.apply(c, {k: v for k, v in data.items() if k != "orgs_purged"})["orgs_purged"] == 0
        assert after_restore.apply(c, data)["orgs_purged"] == 1
        assert not c.scalar(text("SELECT id FROM organizations WHERE id=:org"), key)
        assert not c.scalar(text("SELECT id FROM classrooms WHERE org_id=:org"), key)
        assert after_restore.apply(c, data)["orgs_purged"] == 0
        assert json.loads(json.dumps(after_restore.export(c, since), default=str))["orgs_purged"] == data["orgs_purged"]
        assert snapshot(c, seed.ORG) == neighbor


@pytest.mark.parametrize("legacy", [False, True])
def test_withdrawn_class_photos(files, seeded_db, legacy):
    with seeded_db.begin() as c:
        old, keep = records(c, files)
        photos = {}
        for name in ("solo.jpg", "group.jpg", "cover.jpg", "activity.jpg", "retag.jpg"):
            (files / name).write_bytes(b"[TEST]")
            photo = photos[name] = c.scalar(text("""INSERT INTO class_photos(org_id,classroom_id,uploaded_by,
                taken_on,storage_path,media_type,size_bytes,sha256)
                VALUES (:org,:classroom,:teacher,current_date,:name,'image/jpeg',1,repeat('a',64)) RETURNING id"""),
                dict(old, name=name))
            for child in ([old, keep] if name == "group.jpg" else [old]):
                c.execute(text("""INSERT INTO class_photo_faces(org_id,photo_id,box,det,decision,child_id,embedding)
                    VALUES (:org,:id,'[0,0,1,1]',1,'auto',:child,:face_embedding)"""), dict(child, id=photo,
                    face_embedding=rules.seal_embedding(bytes(2048), table="class_photo_faces")))
        since = c.scalar(text("SELECT now()"))
        point = c.begin_nested()
        withdraw_child.run(c, old["child"])
        data = json.loads(json.dumps(after_restore.export(c, since), default=str))
        point.rollback()
        event = next(e for e in data["events"] if e["detail"].get("withdrawn"))
        assert set(event["detail"]["solo_class_photo_ids"]) == {str(v) for k, v in photos.items() if k != "group.jpg"}
        if legacy:
            del event["detail"]["solo_class_photo_ids"]
        assert after_restore.apply(c, data)["withdrawn_children"] == 1
        assert not c.scalar(text("SELECT id FROM class_photo_faces WHERE child_id=:child"), old)
        items = [{"cover_photo_id": str(photos["cover.jpg"]), "photo_ids": [str(photos["activity.jpg"])]}]
        c.execute(seed_text(c, "UPDATE daily_note_inputs SET activity_items=CAST(:items AS jsonb) WHERE id=:input", writes={"items": 'daily_note_inputs.activity_items'}),
                  dict(old, items=json.dumps(items)))
        c.execute(text("UPDATE class_photo_faces SET child_id=:child WHERE photo_id=:id"), dict(keep, id=photos["retag.jpg"]))
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '364 days' WHERE id=:child"), old)
    assert purge_withdrawn.purge_due() == 0
    key = {"ids": list(photos.values())}
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM class_photos WHERE id=ANY(:ids)"), key) == len(photos)
        assert all((files / name).exists() for name in photos)
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:child"), old)
        plan = purge_withdrawn.plan(c, old["child"])
        assert plan["class_photos"] == plan["class_photo_faces"] == int(not legacy)
        point = c.begin_nested()
        names = purge_withdrawn.run(c, old["child"])
        assert ("solo.jpg" in names) == (not legacy) and (files / "solo.jpg").exists()
        point.rollback()
    assert purge_withdrawn.purge_due() == 1
    with seeded_db.connect() as c:
        kept = set(photos) if legacy else set(photos) - {"solo.jpg"}
        assert set(c.scalars(text("SELECT storage_path FROM class_photos WHERE id=ANY(:ids)"), key)) == kept
        assert {name for name in photos if (files / name).exists()} == kept
        assert set(c.scalars(text("SELECT child_id FROM class_photo_faces WHERE photo_id=:id"),
                             {"id": photos["group.jpg"]})) == {None, keep["child"]}
        assert not c.scalar(text("SELECT id FROM children WHERE id=:child"), old)
        # 두 번째 아이도 퇴소해도 함께 찍은 사진은 단독 사진이 되지 않아요.
        withdraw_child.run(c, keep["child"])
        last = c.scalar(seed_event_query(c, """SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='photo_scope_changed' ORDER BY id DESC LIMIT 1"""))
        assert str(photos["group.jpg"]) not in last["solo_class_photo_ids"]
