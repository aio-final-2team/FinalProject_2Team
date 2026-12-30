"""모임과 참석 답변을 요청 하나의 저장소 잠금 안에서 바꿔요."""

from app.core import meetups as rules
from app.core.errors import ApiError
from app.mock import calendar, feed, notifications, store


def render(user, meetup, children):
    return rules.view(meetup, children, {u.id: u.display_name for u in store.state().users.values()
                                       if u.org_id == user.org_id and u.is_active},
                      {uid: answer for (mid, uid), (answer, _) in store.state().meetup_rsvps.items()
                       if mid == meetup["id"]}, user.id)


def listing(user, classroom_id):
    with store._lock:
        children = feed.context(user, "class", classroom_id)
        return {"items": [render(user, m, children) for m in sorted(store.state().class_meetups.values(),
                          key=lambda m: (m["created_at"], m["id"]), reverse=True)
                          if m["org_id"] == user.org_id and m["classroom_id"] == classroom_id]}


def create(user, classroom_id, body):
    with store._lock:
        children = feed.context(user, "class", classroom_id)
        slots = rules.candidates(body, store.state().classrooms[classroom_id].dismissal_times,
                                 calendar.meeting_events(user, body.date_from, body.date_to))
        meetup = rules.new(user, classroom_id, body, slots)
        store.state().class_meetups[meetup["id"]] = meetup
        feed.record(user, "class_meetup_created", meetup_id=str(meetup["id"]))
        return render(user, meetup, children)


def update(user, meetup_id, action, value=None):
    with store._lock:
        state = store.state()
        meetup = state.class_meetups.get(meetup_id)
        if meetup is None or meetup["org_id"] != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        children = feed.context(user, "class", meetup["classroom_id"])
        if rules.change(meetup, user, action, value):
            if action == "rsvp":
                state.meetup_rsvps[(meetup_id, user.id)] = value, store.now()
                feed.record(user, "class_meetup_rsvped", meetup_id=str(meetup_id))
            else:
                meetup["status"] = "fixed" if action == "fix" else "cancelled"
                meetup["fixed_slot_id"] = value if action == "fix" else meetup["fixed_slot_id"]
                kind = "class_meetup_" + meetup["status"]
                ev = store.Event(state.next_int(), user.org_id, kind, actor_type="user", actor_id=user.id,
                                 detail={"meetup_id": str(meetup_id)})
                state.events.append(ev)
                for uid in {g for c in children.values() if c["classroom_id"] == meetup["classroom_id"]
                            for g in c["guardian_ids"]}:
                    recipient = state.users.get(uid)
                    if recipient and recipient.is_active and recipient.role == "parent":
                        notifications.create(ev, uid, kind, meetup["title"] + " · " + notifications.TITLES[kind])
        return render(user, meetup, children)
