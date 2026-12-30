"""원 개설과 명단을 DB 저장소와 같은 규칙으로 메모리에 담아요."""

from dataclasses import asdict
from uuid import uuid4

from app.core import onboarding as rules, signup
from app.core.config import settings
from app.core.errors import ApiError
from app.mock import store
from app.mock.cards import hand_over_class


def _claimed(row):
    return {**row, "claimed": any(o.get("directory_id") == row["id"] for o in store.state().organizations.values())}


def directory(q, region, limit):
    with store._lock:
        rows = [_claimed(row) for row in store.state().org_directory.values()
                if q.lower() in row["name"].lower() and region.lower() in (row["region"] or "").lower()]
        return sorted(rows, key=lambda r: (r["name"], r["id"]))[:limit]


def _event(user, action, **detail):
    store.add_event(None, action, org_id=user.org_id, actor_type="user", actor_id=user.id, **detail)


def open_director(account, body):
    with store._lock:
        row = store.state().org_directory.get(body.directory_id)
        rules.verify_director(_claimed(row) if row else None, body)
        signup.active_account(store.state().accounts.get(account.id))
        state, org_id, user_id = store.state(), uuid4(), uuid4()
        state.organizations[org_id] = {"name": row["name"], "kind": row["kind"], "region": row["region"],
            "is_virtual": row["source"] == "virtual", "directory_id": row["id"],
            "business_no": body.business_no.replace("-", ""), "verified_at": store.now(),
            "verified_method": settings.business_verifier}
        member = store.User(user_id, org_id, "director", None, None, account.display_name, account_id=account.id, title="원장")
        state.users[user_id] = member
        _event(member, "director_verified", directory_id=str(row["id"]), method=settings.business_verifier)
        return user_id


def org_phone(org_id):
    with store._lock:
        return store.state().organizations[org_id].get("phone")


def set_org_phone(user, phone):
    with store._lock:
        store.state().organizations[user.org_id]["phone"] = phone
        return phone


def create_classroom(user, body):
    with store._lock:
        if any((c.org_id, c.school_year, c.name) == (user.org_id, body.school_year, body.name)
               for c in store.state().classrooms.values()):
            rules.classroom_conflict()
        row = store.Classroom(uuid4(), user.org_id, **body.model_dump())
        store.state().classrooms[row.id] = row
        _event(user, "classroom_created", classroom_id=str(row.id))
        return asdict(row)


def _staff_scope(user, classroom_id, user_id):
    store.classroom_in_scope(user, classroom_id)
    teacher = store.get_user(user_id)
    if teacher is None or teacher.org_id != user.org_id or teacher.role != "teacher" or not teacher.is_active:
        raise ApiError(404, "NOT_FOUND")


def assign_staff(user, classroom_id, user_id, is_homeroom):
    with store._lock:
        _staff_scope(user, classroom_id, user_id)
        rows = store.state().classroom_staff
        rows[:] = [r for r in rows if (r.classroom_id, r.user_id) != (classroom_id, user_id)]
        row = store.ClassroomStaff(classroom_id, user_id, is_homeroom=is_homeroom)
        rows.append(row)
        _event(user, "classroom_staff_assigned", classroom_id=str(classroom_id), user_id=str(user_id),
               is_homeroom=is_homeroom)
        hand_over_class(user, classroom_id, arrived=user_id)
        return asdict(row)


def remove_staff(user, classroom_id, user_id):
    with store._lock:
        _staff_scope(user, classroom_id, user_id)
        rows = store.state().classroom_staff
        before = len(rows)
        rows[:] = [r for r in rows if (r.classroom_id, r.user_id) != (classroom_id, user_id)]
        _event(user, "classroom_staff_assigned", classroom_id=str(classroom_id), user_id=str(user_id), removed=True)
        if len(rows) < before:
            hand_over_class(user, classroom_id, previous=user_id)


def _roster_classroom(user, classroom_id):
    store.classroom_in_scope(user, classroom_id)
    if user.role == "teacher" and not any(r.classroom_id == classroom_id and r.user_id == user.id and r.is_homeroom
            and (r.valid_from is None or r.valid_from <= store.now().date())
            and (r.valid_to is None or r.valid_to >= store.now().date()) for r in store.state().classroom_staff):
        store.deny(user)


def create_child(user, body):
    with store._lock:
        _roster_classroom(user, body.classroom_id)
        row = store.Child(uuid4(), user.org_id, guardian_ids=[], **body.model_dump())
        store.state().children[row.id] = row
        _event(user, "child_registered", child_id=str(row.id), classroom_id=str(row.classroom_id))
        return asdict(row)


def patch_child(user, child_id, body):
    with store._lock:
        row = store.state().children.get(child_id)
        if row is None or row.org_id != user.org_id:
            store.deny(user)
        _roster_classroom(user, row.classroom_id)
        values = body.model_dump(exclude_unset=True)
        rules.check_child_move(user, row.classroom_id, values)
        if "classroom_id" in values:
            _roster_classroom(user, values["classroom_id"])
        for key, value in values.items():
            setattr(row, key, value)
        _event(user, "child_updated", child_id=str(row.id), fields=sorted(values))
        return asdict(row)
