"""모임 상태·참석·알림을 같은 트랜잭션에 저장해요."""

import json

from app.core.pii_fields import event_write, pii_text, read_value
from sqlalchemy import text

from app.core import meetups as rules
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.documents import ports as documents_port
from app.modules.feed import feed
from app.modules.notifications.notifications import enqueue
from app.core.constants import NOTIFICATION_TITLES


def render(connection, user, meetup, children):
    meetup = dict(meetup)
    meetup["slots"] = [dict(s) for s in connection.execute(text(
        "SELECT id,start_at,end_at FROM class_meetup_slots WHERE meetup_id=:id ORDER BY start_at,id"),
        {"id": meetup["id"]}).mappings()]
    users = {key: read_value(value, "users.display_name") for key, value in (dict(connection.execute(text("SELECT id,display_name FROM users WHERE org_id=:org AND is_active"),
                                    {"org": user.org_id}).all())).items()}
    rsvps = dict(connection.execute(text("SELECT guardian_id,attendance FROM class_meetup_rsvps WHERE meetup_id=:id"),
                                    {"id": meetup["id"]}).all())
    return rules.view(meetup, children, users, rsvps)


def listing(user, classroom_id):
    with transaction() as connection:
        children = feed.context(connection, user, "class", classroom_id)
        rows = connection.execute(pii_text("SELECT * FROM class_meetups WHERE org_id=:org AND classroom_id=:class "
                                       "ORDER BY created_at DESC,id DESC", reads=('class_meetups.title', 'class_meetups.place')),
                                  {"org": user.org_id, "class": classroom_id}).mappings().all()
        return {"items": [render(connection, user, m, children) for m in rows]}


def create(user, classroom_id, body):
    with transaction() as connection:
        children = feed.context(connection, user, "class", classroom_id)
        times = connection.scalar(text("SELECT dismissal_times FROM classrooms WHERE id=:id AND org_id=:org"),
                                  {"id": classroom_id, "org": user.org_id})
        slots = rules.candidates(body, times, documents_port.calendar_items(user, body.date_from, body.date_to))
        meetup = rules.new(user, classroom_id, body, slots)
        connection.execute(pii_text("""
            INSERT INTO class_meetups(id,org_id,classroom_id,organizer_id,title,place,created_at)
            VALUES (:id,:org_id,:classroom_id,:organizer_id,:title,:place,:created_at)
        """, writes={'title': 'class_meetups.title', 'place': 'class_meetups.place'}), meetup)
        for slot in slots:
            connection.execute(text("""
                INSERT INTO class_meetup_slots(id,org_id,meetup_id,start_at,end_at)
                VALUES (:id,:org,:meetup,:start_at,:end_at)
            """), slot | {"org": user.org_id, "meetup": meetup["id"]})
        feed.record(connection, user, "class_meetup_created", meetup_id=str(meetup["id"]))
        return render(connection, user, meetup, children)


def update(user, meetup_id, action, value=None):
    with transaction() as connection:
        row = connection.execute(pii_text("SELECT * FROM class_meetups WHERE id=:id AND org_id=:org FOR UPDATE", reads=('class_meetups.title', 'class_meetups.place')),
                                 {"id": meetup_id, "org": user.org_id}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        children = feed.context(connection, user, "class", row["classroom_id"])
        meetup = dict(row) | {"slots": render(connection, user, row, children)["slots"]}
        if rules.change(meetup, user, action, value):
            if action == "rsvp":
                connection.execute(text("""
                    INSERT INTO class_meetup_rsvps(org_id,meetup_id,guardian_id,attendance)
                    VALUES (:org,:id,:user,:answer) ON CONFLICT (meetup_id,guardian_id)
                    DO UPDATE SET attendance=EXCLUDED.attendance,updated_at=clock_timestamp()
                """), {"org": user.org_id, "id": meetup_id, "user": user.id, "answer": value})
                feed.record(connection, user, "class_meetup_rsvped", meetup_id=str(meetup_id))
            else:
                meetup["status"] = "fixed" if action == "fix" else "cancelled"
                if action == "fix":
                    meetup["fixed_slot_id"] = value
                connection.execute(text("UPDATE class_meetups SET status=:status,fixed_slot_id=:fixed_slot_id WHERE id=:id"), meetup)
                kind = "class_meetup_" + meetup["status"]
                event = event_write(connection, """
                    INSERT INTO events(org_id,actor_type,actor_id,action,detail,secure_detail)
                    VALUES (:org,'user',:user,:kind,CAST(:detail AS jsonb),:secure_detail) RETURNING id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at,daily_note_id
                """, {"org": user.org_id, "user": user.id, "kind": kind, "id": meetup_id, "detail": json.dumps({"meetup_id": str(meetup_id)})}, returning=True).mappings().one()
                for uid in connection.scalars(text("""
                    SELECT DISTINCT u.id FROM child_guardians g JOIN children c ON (c.id,c.org_id)=(g.child_id,g.org_id)
                    JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
                    WHERE c.org_id=:org AND c.classroom_id=:class AND u.role='parent' AND u.is_active
                """), {"org": user.org_id, "class": meetup["classroom_id"]}):
                    enqueue(connection, event, None, uid, kind, meetup["title"] + " · " + NOTIFICATION_TITLES[kind])
        return render(connection, user, meetup, children)
