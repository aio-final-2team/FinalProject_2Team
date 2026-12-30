"""반 보호자가 모임을 열면 원 행사와 하원 시간을 피한 후보를 받아요."""

from datetime import datetime, time, timedelta
from uuid import uuid4

from app.core.errors import ApiError
from app.core.schedule import KST


def now():
    return datetime.now(KST)


def candidates(body, dismissal_times, events):
    """날마다 하나씩 돌아가며 셋을 골라요. 날이 모자라면 같은 날에서 더 채워요. events는 그날 모이는 원 행사만이에요."""
    now_at, days = now(), []
    for n in range((body.date_to - body.date_from).days + 1):
        day = body.date_from + timedelta(days=n)
        weekend = day.weekday() >= 5
        # 원 일정은 날짜만 알려 줘요. 행사 시각을 추측하지 않고 그날 전체를 피해요.
        blocked = any(e["date"] <= day <= (e["end_date"] or e["date"]) for e in events)
        if weekend != (body.preference == "weekend_day") or blocked or not (weekend or dismissal_times):
            continue
        start = datetime.combine(day, time(10 if weekend else 18), KST)
        limit = datetime.combine(day, time(17 if weekend else 21), KST)
        open_times = []
        while start + timedelta(minutes=body.duration_minutes) <= limit:
            end = start + timedelta(minutes=body.duration_minutes)
            if start > now_at and (weekend or all(end <= datetime.combine(day, t, KST) - timedelta(minutes=30)
                              or start >= datetime.combine(day, t, KST) + timedelta(minutes=30)
                              for t in dismissal_times)):
                open_times.append({"id": uuid4(), "start_at": start, "end_at": end})
            start += timedelta(minutes=30)
        days.append(open_times)
    turns = [times[n] for n in range(3) for times in days if n < len(times)]
    return sorted(turns[:3], key=lambda slot: slot["start_at"])


def new(user, classroom_id, body, slots):
    if not slots:
        raise ApiError(422, "VALIDATION_FAILED", message="가능한 시간이 없어요. 날짜나 시간대를 바꿔 주세요.")
    return {"id": uuid4(), "org_id": user.org_id, "classroom_id": classroom_id, "organizer_id": user.id,
            "title": body.title, "place": body.place, "status": "open", "fixed_slot_id": None,
            "created_at": datetime.now(KST), "slots": slots}


def view(meetup, children, users, rsvps, viewer_id):
    attending = sorted(uid for uid, answer in rsvps.items() if answer == "yes" and uid in users
                       and any(uid in c["guardian_ids"] and c["classroom_id"] == meetup["classroom_id"]
                               for c in children.values()))
    names = [users[uid] + "(" + ", ".join(sorted(c["display_name"] for c in children.values()
             if c["classroom_id"] == meetup["classroom_id"] and uid in c["guardian_ids"])) + ")" for uid in attending]
    return {k: meetup[k] for k in ("id", "classroom_id", "organizer_id", "title", "place", "status",
                                   "fixed_slot_id", "created_at", "slots")} | {
        "attendees": names, "attendance_count": len(names), "my_attendance": rsvps.get(viewer_id),
        "notice": None if meetup["slots"] else "가능한 시간이 없어요. 다른 날짜를 골라 주세요."}


def change(meetup, user, action, value):
    if action == "rsvp" and not meetup["slots"]:
        raise ApiError(422, "VALIDATION_FAILED", message="후보 시간이 없어 참석에 답할 수 없어요.")
    if action != "rsvp" and meetup["organizer_id"] != user.id:
        raise ApiError(403, "FORBIDDEN")
    target = "fixed" if action == "fix" else "cancelled"
    if action == "fix" and value not in {s["id"] for s in meetup["slots"]}:
        raise ApiError(422, "VALIDATION_FAILED")
    if action != "rsvp" and meetup["status"] == target:
        if action == "fix" and value != meetup["fixed_slot_id"]:
            raise ApiError(409, "INVALID_TRANSITION")
        return False
    if meetup["status"] == "cancelled" or (action == "fix" and meetup["status"] != "open"):
        raise ApiError(409, "INVALID_TRANSITION")
    if action in ("rsvp", "fix") and passed(meetup, value if action == "fix" else None):
        raise ApiError(409, "INVALID_TRANSITION", message=PASSED_MESSAGE)
    return True


PASSED_MESSAGE = "이미 지난 모임이라 참석 응답이나 시간 정하기를 할 수 없어요."


def passed(meetup, slot_id=None):
    """정한 시간이 지났거나(정해진 모임), 후보 시간이 모두 지났으면(열린 모임) 지난 모임이에요.
    slot_id를 주면 그 후보가 지났는지만 봐요(지난 후보로 시간을 정하지 않게)."""
    starts = {s["id"]: _at(s["start_at"]) for s in meetup["slots"]}
    if slot_id is not None:
        return starts[slot_id] <= now()
    if meetup["status"] == "fixed" and meetup["fixed_slot_id"] in starts:
        return starts[meetup["fixed_slot_id"]] <= now()
    return bool(starts) and all(start <= now() for start in starts.values())


def _at(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value
