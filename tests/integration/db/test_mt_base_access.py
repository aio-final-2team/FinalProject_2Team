"""[TEST] 실제 HTTP 응답, 별도 접근 기록 연결, 역할·원·기간별 집계를 함께 본다."""

import json
import logging
from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import access_log, config, log_policy, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation
from tests.integration.db.test_a_schedule import booked as booked, run
from tests.integration.db.test_photos import auth

BASE = "/api/v1"
SECRET = "[TEST] 민감한 관찰과 질문"
PHONE = "01033334444"


def audit(engine):
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM access_logs ORDER BY id")).mappings().all()
    for private in (SECRET, PHONE, "parent01", seed.DEMO_PASSWORD, "하늘", "Bearer ", "storage_path"):
        assert private not in str(rows)
    return rows


def test_auth_and_admin(db_client, seeded_db, monkeypatch, caplog):
    url = BASE + "/auth/login"
    failed = db_client.post(url, json=dict(login_id="parent01", password=SECRET))
    assert failed.status_code == 401
    assert db_client.post(url, json={}).status_code == 422
    ok = db_client.post(url, json=dict(login_id="director01", password=seed.DEMO_PASSWORD)).json()
    assert db_client.post(BASE + "/auth/refresh", json={"refresh_token": ok["refresh_token"]}).status_code == 200
    header = {"Authorization": "Bearer " + ok["access_token"]}
    assert db_client.get(BASE + "/overview", headers=header).status_code == 200
    rows = audit(seeded_db)
    assert [(r.action, r.result, r.user_id) for r in rows] == [
        ("login", "failed", None), ("login", "invalid", None), ("login", "ok", seed.DIRECTOR),
        ("refresh", "ok", seed.DIRECTOR), ("admin", "ok", seed.DIRECTOR)]
    assert rows[0].trace_id == failed.headers["X-Request-ID"] and rows[0].org_id is None
    assert rows[-1].resource_type == "overview" and rows[-1].role == "director"
    assert ok["access_token"] not in str(rows) and ok["refresh_token"] not in str(rows)
    monkeypatch.setattr(access_log, "write", lambda *_: (_ for _ in ()).throw(RuntimeError(SECRET)))
    assert db_client.get(BASE + "/overview", headers=header).status_code == 200
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text


def test_auth_limits(db_client, seeded_db):
    url = BASE + "/auth/phone/"
    for _ in range(2):
        assert db_client.post(url + "start", json={"phone": PHONE}).status_code == 202
    for values, status in [("expires_at=now()", 422), ("attempts=5", 429)]:
        with seeded_db.begin() as c:
            c.execute(text(f"UPDATE phone_verifications SET {values} WHERE phone=:phone"), dict(phone=PHONE))
        assert db_client.post(url + "verify", json=dict(phone=PHONE, code="555555")).status_code == status
    rows = audit(seeded_db)
    assert [r.result for r in rows] == ["ok", "reissued", "CODE_EXPIRED", "LOCKED"]
    assert all(r.user_id is None and r.resource_id is None for r in rows) and "555555" not in str(rows)


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_view_and_reactions(db_client, seeded_db, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    key = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, teacher=seed.TEACHER, parent=seed.PARENT,
               content=json.dumps({"items": [dict(key="day", label="하루", value=SECRET,
                                                  source={"type": "teacher_input"})]}, ensure_ascii=False), body=SECRET)
    with seeded_db.begin() as c:
        since = c.scalar(text("SELECT now()"))
        key["input"] = c.scalar(text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
            VALUES (:org,:room,current_date,:teacher) RETURNING id"""), key)
        key["note"], day = c.execute(text("""INSERT INTO daily_notes
            (org_id,input_id,child_id,note_date,content,status,confirmed_by,confirmed_at,sent_at)
            VALUES (:org,:input,:child,current_date,CAST(:content AS jsonb),'sent',:teacher,now(),now())
            RETURNING id,note_date"""), key).one()
        key["req"] = c.scalar(text("""INSERT INTO requests
            (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,source_note_id)
            VALUES (:org,:room,:child,:parent,'note','inquiry',:body,:note) RETURNING id"""), key)
        c.execute(text("""INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body)
            VALUES (:org,:req,'user',:parent,:body),(:org,:req,'user',:teacher,:body),
                   (:org,:req,'user',:parent,:body)"""), key)
        c.execute(text("""INSERT INTO requests
            (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,previous_request_id)
            VALUES (:org,:room,:child,:parent,'again','inquiry',:body,:req)"""), key)
    parent, teacher = auth(seed.PARENT), auth(seed.TEACHER)
    url = f"{BASE}/daily-notes?date={day}"
    assert SECRET in db_client.get(url, headers=parent).text
    assert len(audit(seeded_db)) == 1
    assert SECRET in db_client.get(url + f"&classroom_id={seed.CLASS_STAR}", headers=teacher).text
    assert not db_client.get(url + "&page=2", headers=parent).json()["items"]
    url = f"{BASE}/requests/{key['req']}"
    assert SECRET in db_client.get(url, headers=parent).text
    assert db_client.get(url, headers=auth(seed.PARENT_OTHER)).status_code == 404
    rows = audit(seeded_db)
    assert [(r.role, r.resource_id) for r in rows if r.resource_type == "daily_note"] == [
        ("parent", str(key["note"])), ("teacher", str(key["note"]))]
    assert rows[3].resource_type == "reply" and rows[3].resource_id == str(key["req"])
    assert rows[4].result != "ok"
    counts = access_log.reaction_counts
    assert counts(seed.ORG, "daily_note", since) == dict(views=1, followups=1, reinquiries=1)
    assert counts(seed.ORG, "reply", since) == dict(views=1, followups=1, reinquiries=1)
    assert counts(seed.NEIGHBORHOOD_ORG, "daily_note", since) == dict(views=0, followups=0, reinquiries=0)
    with seeded_db.begin() as c:
        later = c.scalar(text("SELECT now()"))
        c.execute(text("UPDATE access_logs SET created_at=now()-interval '731 days' WHERE role='teacher'"))
        c.execute(text("UPDATE access_logs SET created_at=now()-interval '729 days' WHERE role='parent'"))
    assert not any(counts(seed.ORG, "reply", later).values())
    log_policy.purge_expired()
    assert [r.role for r in audit(seeded_db)] == ["parent"] * 4


def test_photos_allowed_denied_and_missing(db_client, seeded_db, tmp_path, monkeypatch):
    from app.core import media

    url = BASE + "/photos/{}/file"
    parent = auth(seed.PARENT)
    assert db_client.get(url.format(seed.demo_id("f02")), headers=parent).status_code == 200
    assert db_client.get(url.format(seed.demo_id("f04")), headers=parent).status_code == 200
    with seeded_db.begin() as c:
        c.execute(text("DELETE FROM child_guardians WHERE user_id=:user"), dict(user=seed.PARENT))
    assert db_client.get(url.format(seed.demo_id("f02")), headers=parent).status_code == 403
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    assert db_client.get(url.format(seed.demo_id("f04")), headers=auth(seed.TEACHER)).status_code == 404
    assert db_client.get(f"{BASE}/class-photos/{uuid4()}/file", headers=parent).status_code == 404
    rows = audit(seeded_db)
    assert [(r.resource_type, r.result) for r in rows] == [
        ("feed_photo.class", "ok"), ("feed_photo.org", "ok"), ("feed_photo.class", "denied"),
        ("feed_photo.org", "missing"), ("class_photo", "missing")]
    assert all(r.action == "view" for r in rows) and str(tmp_path) not in str(rows)


def test_teacher_memo_records_and_review(db_client, seeded_db, booked, caplog):
    caplog.set_level(logging.INFO)
    bid, teacher = booked
    with seeded_db.begin() as c:
        record, day = c.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,current_date,:body,:author) RETURNING id,note_date"""),
            dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, body=SECRET, author=teacher.id)).one()
        c.execute(text("""INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path)
            VALUES (:org,:bid,:author,:body)"""), dict(org=seed.ORG, bid=bid, author=teacher.id, body=SECRET))
        assert SECRET in str(preparation.private_memo(c, seed.ORG, teacher, bid))
        with pytest.raises(PermissionError):
            preparation.private_memo(c, seed.ORG, users.get_user(seed.DIRECTOR), bid)
    run(seeded_db, "consult_prep", bid)
    for path in (f"/consultations/{bid}/note", f"/classrooms/{seed.CLASS_STAR}/records?date={day}", "/staff/reviews"):
        response = db_client.get(BASE + path, headers=auth(teacher.id))
        assert response.status_code == 200, response.text
    rows = audit(seeded_db)
    # 검토함 목록은 준비 근거 요약을 읽고(1건) 빈 칸을 알리려 준비 자료를 한 번 더 읽고(1건), 목록을 연 것도 따로 남아(1건) 담임 열람이 셋이에요.
    assert [(r.role, r.result) for r in rows if r.resource_type == "consult_prep"] == [
        ("teacher", "ok"), ("director", "denied"), ("teacher", "ok"), ("teacher", "ok"), ("teacher", "ok")]
    assert any(r.resource_id == str(record) and r.resource_type == "daily_record" for r in rows)
    assert any(r.resource_type == "consultation_note" for r in rows)
    assert SECRET not in caplog.text and "summaries=0 observations=1" in caplog.text


def test_kakao_link_and_expired_credentials(db_client, seeded_db, monkeypatch):
    from app.core import kakao
    from app.core.account_auth import issue_scoped_token
    from tests.integration.api.test_signup_lifecycle import REDIRECT, kakao_login

    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_provider="mock", kakao_redirect_uris=(REDIRECT,)))
    response = kakao_login(db_client, identity="private-user")
    assert response.status_code == 200 and response.json()["kakao_link_token"]
    refresh = issue_scoped_token("refresh", -1)
    assert db_client.post(BASE + "/auth/refresh", json=dict(refresh_token=refresh)).status_code == 401
    token = issue_scoped_token("account", -1, sub=str(uuid4()), ver=1)
    assert db_client.post(BASE + "/auth/switch", headers={"Authorization": "Bearer " + token},
                          json=dict(user_id=str(uuid4()))).status_code == 401
    rows = audit(seeded_db)
    assert [(r.action, r.result) for r in rows[1:]] == [
        ("login", "unlinked"), ("refresh", "expired"), ("switch", "expired")]
    assert all(s not in str(rows) for s in (token, refresh, "private-user", REDIRECT, response.json()["kakao_link_token"]))


def test_class_photo_denial_is_not_missing(db_client, seeded_db, monkeypatch, tmp_path):
    from app.core import media
    from app.modules.photos import class_photos
    from tests.integration.db.test_pr2fix_b import analyze, upload, DAY

    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    teacher = users.get_user(seed.TEACHER)
    pid = upload(teacher)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    class_photos.assign(teacher, pid, face["id"], seed.CHILD)
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])
    path = BASE + f"/class-photos/{pid}/file"
    assert db_client.get(path, headers=auth(seed.PARENT)).status_code == 200
    assert db_client.get(path, headers=auth(seed.PARENT_OTHER)).status_code == 404
    rows = audit(seeded_db)
    assert [(r.resource_type, r.resource_id, r.result) for r in rows] == [
        ("class_photo", str(pid), "ok"), ("class_photo", str(pid), "denied")]
    assert str(seed.CHILD) not in str(rows) and str(tmp_path) not in str(rows)


def test_screen_and_rollback_isolation(db_client, seeded_db, caplog):
    caplog.set_level(logging.INFO)
    payload = dict(platform="app", route_kind=[10, 1], failed=True, overview=True)
    assert db_client.post(BASE + "/telemetry/screens", headers=auth(seed.DIRECTOR), json=payload).status_code == 204
    row, = audit(seeded_db)
    assert (row.role, row.action, row.resource_type, row.resource_id, row.result) == (
        "director", "screen", "overview", "app", "failed")
    with seeded_db.begin() as c:
        assert log_policy.row_counts(c, dict(n="test_absent_resource"), dict(body=SECRET)) is None
        assert c.scalar(text("SELECT 1")) == 1
    assert SECRET not in caplog.text and "기록 실패" in caplog.text


def test_removal_candidates_are_counted(db_client, seeded_db, monkeypatch):
    """[TEST] 지울 후보 API는 누가 불러도, 막혀도 'call' 한 줄씩 남는다. 원래 남던 기록은 그대로 남는다."""
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    face = f"/photos/{uuid4()}/faces/{uuid4()}"
    calls = [
        (seed.TEACHER, "post", "/daily-notes/close", dict(classroom_id=str(uuid4()), note_date=str(datetime.now(KST).date()))),
        (seed.TEACHER, "patch", face, dict(confirmed=True)),
        (seed.PARENT, "post", "/staff/instructions", dict(classroom_id=str(seed.CLASS_STAR), body=SECRET)),
        (seed.DIRECTOR, "patch", face, dict(confirmed=True)),
        (seed.TEACHER, "get", face.rsplit("/", 1)[0], None),
    ]
    codes = [db_client.request(verb.upper(), BASE + path, headers=auth(user), json=body).status_code
             for user, verb, path, body in calls]
    assert codes[2] == 403 and all(code < 500 for code in codes), codes
    rows = audit(seeded_db)
    assert [(r.user_id, r.role, r.action, r.resource_type, r.result) for r in rows] == [
        (seed.TEACHER, "teacher", "call", "resources.close_notes", rows[0].result),
        (seed.TEACHER, "teacher", "call", "feed.face_confirm", "missing"),
        (seed.PARENT, "parent", "call", "staff_instructions.submit", "denied"),
        (seed.DIRECTOR, "director", "admin", "feed_photo", "missing"),
        (seed.DIRECTOR, "director", "call", "feed.face_confirm", "missing"),
        (seed.TEACHER, "teacher", "view", "feed_photo", "missing"),
        (seed.TEACHER, "teacher", "call", "feed.face_review", "missing")], codes
