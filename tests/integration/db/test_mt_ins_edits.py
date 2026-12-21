"""[TEST] 공통 계약대로 발송 이력을 넣고 로그인한 원의 통계와 운영 출력을 대조한다."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_write
from app.core.pii_fields import pii_json


from app.core import config
from app.core.log_policy import edit_metrics
from app.core.schedule import KST
from app.mock import seed
from tests.integration.db.test_photos import auth

URL = "/api/v1/staff/insights/edits"
MONDAY = datetime(2026, 12, 14, tzinfo=KST)
PRIVATE = "[TEST] 상담 원문"
HEADER = {"since": "2026-12-07"}


def create_request(c):
    return c.scalar(pii_json("""INSERT INTO requests(org_id,classroom_id,requester_id,client_request_id,type,body,status)
        VALUES (:org,:room,:user,:key,'inquiry',:_pii_body,'completed') RETURNING id""", writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': '[TEST]'}),
        dict(org=seed.ORG, room=seed.CLASS_STAR, user=seed.PARENT, key=str(uuid4())))


def event(c, at, distance=0, *, feature="daily_note", teacher=seed.TEACHER, org=seed.ORG, seconds=None, request=None,
          action="sent"):
    end = at + timedelta(seconds=seconds) if seconds is not None else None
    edit = edit_metrics(PRIVATE, PRIVATE[:-distance] if distance else PRIVATE, at, end,
                        end + timedelta(seconds=2 * seconds) if end else None)
    detail = json.dumps(dict(feature=feature, edit=edit), ensure_ascii=False)
    assert PRIVATE not in detail
    event_write(c, """INSERT INTO events(org_id,actor_type,actor_id,request_id,action,detail,secure_detail,created_at)
        VALUES (:org,'user',:actor,:req,:action,CAST(:detail AS jsonb),:secure_detail,:at)""", dict(org=org, actor=teacher, req=request, action=action, detail=detail, at=at))


@pytest.mark.parametrize("design,level", [("legacy", "basic"), ("a", "debug")])
def test_ten_events_and_cli(db_client, seeded_db, monkeypatch, capsys, design, level):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=level))
    with seeded_db.begin() as c:
        for i in range(10):
            event(c, MONDAY, i % 4, seconds=i * 3)
        event(c, MONDAY, org=seed.NEIGHBORHOOD_ORG, teacher=seed.NEIGHBORHOOD_PARENT)
        event(c, MONDAY, feature=None)
        event(c, MONDAY - timedelta(days=8))
        c.execute(text("""INSERT INTO access_logs(org_id,role,resource_type,action,result,created_at)
            VALUES (:org,'parent','daily_note','view','ok',:at),(:other,'parent','daily_note','view','ok',:at),
              (:org,'teacher','daily_note','view','ok',:at),(:org,'parent','daily_note','view','denied',:at)
        """), dict(org=seed.ORG, other=seed.NEIGHBORHOOD_ORG, at=MONDAY))
    response = db_client.get(URL, headers=auth(seed.DIRECTOR), params=HEADER)
    assert response.status_code == 200
    data = response.json()
    row, = data["items"]
    assert row == dict(week="2026-12-14", feature="daily_note", classroom_id=str(seed.CLASS_STAR),
                       teacher_id=str(seed.TEACHER), count=10, unchanged_rate=0.3, avg_edit_distance=1.3,
                       avg_edit_ratio=pytest.approx(1.3 / len(PRIVATE)), median_seconds_draft_to_confirm=13.5,
                       median_seconds_confirm_to_send=27)
    assert data["org_reactions"]["daily_note"]["views"] == 1
    assert set(data["org_reactions"]["daily_note"]) == {"views", "followups", "reinquiries"}
    from tools.insights.edit_insights import main

    capsys.readouterr()
    main([str(seed.DIRECTOR), "--since", HEADER["since"]])
    assert json.loads(capsys.readouterr().out)["edits"] == data
    with pytest.raises(SystemExit):
        main([str(seed.TEACHER)])
    with seeded_db.connect() as c:
        audit = c.execute(text("SELECT * FROM access_logs")).all()
        assert any(r.role == "director" and r.result == "ok" for r in audit)
        assert PRIVATE not in str(audit) + response.text


def test_scopes_missing_times_and_week_boundary(db_client, seeded_db):
    with seeded_db.begin() as c:
        event(c, MONDAY - timedelta(seconds=1), feature="reply", seconds=5)
        event(c, MONDAY, feature="reply", seconds=1)
        event(c, MONDAY, feature="reply")
        event(c, MONDAY, feature="consultation_note")
        event(c, MONDAY, feature="reply", teacher=seed.TEACHER_OTHER)
        event(c, MONDAY, feature="reply", teacher=seed.TEACHER_OTHER, request=create_request(c))
        event(c, MONDAY, feature="unsupported")
    headers = auth(seed.DIRECTOR)
    data = db_client.get(URL, headers=headers, params=HEADER).json()
    assert PRIVATE not in str(data)
    assert len(data["items"]) == 5
    assert sum(x["count"] for x in data["items"]) == 6
    assert {x["week"] for x in data["items"]} == {"2026-12-07", "2026-12-14"}
    assert next(x for x in data["items"] if x["count"] == 2)["median_seconds_draft_to_confirm"] == 1
    assert next(x for x in data["items"] if x["feature"] == "consultation_note")["median_seconds_confirm_to_send"] is None
    subset = db_client.get(URL, headers=headers, params={"classroom_id": str(seed.CLASS_SUN)}).json()["items"]
    assert len(subset) == 1 and subset[0]["teacher_id"] == str(seed.TEACHER_OTHER)
    assert db_client.get(URL, headers=headers, params={"classroom_id": str(seed.NEIGHBORHOOD_CLASS)}).status_code == 404
    for role in (seed.TEACHER, seed.PARENT):
        assert db_client.get(URL, headers=auth(role)).status_code == 403


def test_approved_preference_counts(seeded_db):
    with seeded_db.begin() as c:
        for i, (target, applicable, applied) in enumerate([
            ("approved_reply", True, True), ("approved_reply", True, False), ("approved_reply", False, True),
            ("approved_reply", None, None), ("draft", True, True)
        ]):
            c.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,
                rubric_version,score,criteria,created_at) VALUES(:org,'reply',:target,:id,'test','1',1,
                CAST(:criteria AS jsonb),:at)"""), dict(org=seed.ORG, target=target, id=str(i), at=MONDAY,
                criteria=json.dumps(dict(preference_applicable=applicable, preference_applied=applied))))
        assert PRIVATE not in str(c.execute(text("SELECT criteria FROM ai_eval_scores")).all())
    from tools.insights.edit_insights import preferences

    assert preferences(seed.ORG, MONDAY) == {"judged": 3, "applicable": 2, "applied": 1}
    assert preferences(seed.NEIGHBORHOOD_ORG, MONDAY) == {"judged": 0, "applicable": 0, "applied": 0}

    with seeded_db.begin() as c:
        c.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,
            rubric_version,score,criteria,created_at) VALUES(:org,'reply','approved_reply','0','test','2',1,
            CAST(:criteria AS jsonb),:at)"""), dict(org=seed.ORG, at=MONDAY + timedelta(seconds=1),
            criteria=json.dumps(dict(preference_applicable=True, preference_applied=False))))
    latest = preferences(seed.ORG, MONDAY)
    assert latest == {"judged": 3, "applicable": 2, "applied": 0}
    assert PRIVATE not in str(latest)


def test_ambiguous_room_and_non_metrics(db_client, seeded_db):
    with seeded_db.begin() as c:
        c.execute(text("""INSERT INTO classroom_staff(classroom_id,org_id,user_id)
                       VALUES (:room,:org,:teacher)"""), dict(room=seed.CLASS_SUN, org=seed.ORG, teacher=seed.TEACHER))
        event(c, MONDAY, seconds=0)
        event(c, MONDAY, teacher=seed.PARENT)
        event(c, MONDAY, request=create_request(c), feature="reply")
        event_write(c, """INSERT INTO events(org_id,actor_type,actor_id,action,detail,secure_detail,created_at)
            VALUES (:org,'user',:actor,'sent',CAST(:detail AS jsonb),:secure_detail,:at)""", dict(org=seed.ORG, actor=seed.TEACHER, at=MONDAY, detail=json.dumps({
                      "feature": "reply", "edit": {"edit_distance": "bad", "edit_ratio": 0, "unchanged": True}})))
    response = db_client.get(URL, headers=auth(seed.DIRECTOR))
    assert response.status_code == 200
    daily, reply = response.json()["items"]
    assert daily["count"] == 1 and daily["classroom_id"] is None and daily["median_seconds_draft_to_confirm"] == 0
    assert reply["count"] == 1 and reply["classroom_id"] == str(seed.CLASS_STAR)
    assert PRIVATE not in response.text


def test_only_final_events_and_korean_staff_dates(db_client, seeded_db):
    with seeded_db.begin() as c:
        c.execute(text("UPDATE classroom_staff SET valid_from=:day WHERE org_id=:org AND user_id=:teacher"),
                  dict(day=MONDAY.date(), org=seed.ORG, teacher=seed.TEACHER))
        event(c, MONDAY, seconds=0, action="daily_note_sent")
        event(c, MONDAY, 1, action="daily_note_edited")
        event(c, MONDAY, 2, action="daily_note_confirmed")
        event(c, MONDAY, 3, action="approved", feature="reply")
    response = db_client.get(URL, headers=auth(seed.DIRECTOR))
    assert response.status_code == 200
    row, = response.json()["items"]
    assert (row["count"], row["unchanged_rate"], row["classroom_id"]) == (1, 1, str(seed.CLASS_STAR))
    assert PRIVATE not in response.text


def test_confirmed_consultation_and_views_without_edits(db_client, seeded_db):
    with seeded_db.begin() as c:
        event(c, MONDAY, feature="consultation_note", action="checked", seconds=2)
        c.execute(text("UPDATE events SET to_status='confirmed' WHERE org_id=:org AND detail->>'feature'='consultation_note'"),
                  dict(org=seed.ORG))
        c.execute(text("""INSERT INTO access_logs(org_id,role,resource_type,action,result,created_at)
                          VALUES (:org,'parent','daily_note','view','ok',:at)"""), dict(org=seed.ORG, at=MONDAY))
    response = db_client.get(URL, headers=auth(seed.DIRECTOR))
    assert response.status_code == 200
    row, = response.json()["items"]
    assert row["feature"] == "consultation_note" and row["count"] == 1
    assert response.json()["org_reactions"]["daily_note"]["views"] == 1
    assert PRIVATE not in response.text
