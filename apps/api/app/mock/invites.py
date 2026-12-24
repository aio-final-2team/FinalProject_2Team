"""초대·연결 승인과 알림을 한 번의 메모리 잠금 안에서 처리해요."""

from uuid import uuid4

from app.core import invites as rules, signup, sms
from app.core.constants import SIGNUP_INVITE_MESSAGE
from app.core.errors import ApiError
from app.mock import notifications, onboarding, store


def _event(org_id, actor_id, action, **detail):
    return store.add_event(None, action, org_id=org_id, actor_type="user" if actor_id else "system",
                           actor_id=actor_id, **detail)


def _child(user, child_id):
    child = store.state().children.get(child_id)
    if child is None or child.org_id != user.org_id:
        store.deny(user)
    onboarding._roster_classroom(user, child.classroom_id)
    return child


def create(user, body):
    with store._lock:
        rules.check_inviter(user, body.kind)
        if body.child_id:
            _child(user, body.child_id)
        row, code = rules.new_invite(user, body)
        sms.send(row["phone"], SIGNUP_INVITE_MESSAGE.format(code=code))
        for old in store.state().invites.values():
            if (old["org_id"], old["phone"], old["kind"], old["child_id"]) == (
                    user.org_id, body.phone, body.kind, body.child_id) and rules.live(old):
                old["revoked_at"] = signup.now()
                _event(user.org_id, user.id, "invite_revoked", invite_id=str(old["id"]))
        store.state().invites[row["id"]] = row
        _event(user.org_id, user.id, "invite_created", invite_id=str(row["id"]), kind=row["kind"])
        return dict(row), code


def listing(user):
    with store._lock:
        return sorted((dict(r) for r in store.state().invites.values() if r["org_id"] == user.org_id
                       and (user.role == "director" or r["created_by"] == user.id)),
                      key=lambda r: (r["created_at"], r["id"]), reverse=True)


def revoke(user, invite_id):
    with store._lock:
        row = store.state().invites.get(invite_id)
        if row is None or row["org_id"] != user.org_id or (user.role != "director" and row["created_by"] != user.id):
            store.deny(user)
        if row["used_at"]:
            raise ApiError(409, "INVITE_USED", "이미 사용한 초대예요.")
        if row["revoked_at"] is None:
            row["revoked_at"] = signup.now()
            _event(user.org_id, user.id, "invite_revoked", invite_id=str(invite_id))


def _membership(account, org_id, role):
    member = next((u for u in store.state().users.values()
                   if (u.account_id, u.org_id, u.role) == (account.id, org_id, role)), None)
    if member is None:
        member = store.User(uuid4(), org_id, role, None, None, account.display_name, account_id=account.id)
        store.state().users[member.id] = member
    elif not member.is_active:
        member.is_active, member.token_version = True, member.token_version + 1
        member.display_name = account.display_name
    return member


def _used(invite, member):
    invite.update(used_at=signup.now(), used_by_account=member.account_id)
    _event(member.org_id, member.id, "invite_used", invite_id=str(invite["id"]))


def _view(row):
    child = store.state().children[row["child_id"]]
    account = store.state().accounts[row["account_id"]]
    return {**row, "child_name": child.display_name, "classroom_id": child.classroom_id,
            "display_name": account.display_name}


def _notify(row):
    child, state = store.state().children[row["child_id"]], store.state()
    at = store.now().date()
    recipients = {s.user_id for s in state.classroom_staff if s.classroom_id == child.classroom_id
                  and s.is_homeroom and (s.valid_from is None or s.valid_from <= at)
                  and (s.valid_to is None or s.valid_to >= at)
                  and (u := state.users.get(s.user_id)) and u.is_active and u.role == "teacher"}
    if not recipients:
        recipients = {u.id for u in state.users.values() if u.org_id == child.org_id and u.role == "director" and u.is_active}
    ev = _event(child.org_id, None, "join_requested", join_request_id=str(row["id"]), child_id=str(child.id))
    for recipient in recipients:
        notifications.create(ev, recipient, "join_requested", body=f"{child.display_name} 보호자 연결 요청이 왔어요.")


def join(account, body):
    with store._lock:
        saved = store.state().accounts[account.id]
        if not saved.is_active or saved.phone != account.phone:
            raise ApiError(401, "UNAUTHENTICATED")
        failures = rules.recent_failures(saved.join_failures)
        error = rules.rate_error(failures)
        if error:
            raise error
        invite = next((r for r in store.state().invites.values()
                       if r["code_hash"] == signup.hash_code(body.code, purpose="invite")), None)
        child = store.state().children.get(invite["child_id"]) if invite else None
        requested = any(r["invite_id"] == invite["id"] for r in store.state().join_requests.values()) if invite else False
        error = rules.join_error(invite, account, body.child_birth_date, child.birth_date if child else None, requested)
        if error:
            failures.append(signup.now())
            saved.join_failures = failures
            raise rules.rate_error(failures) or error
        saved.join_failures = failures
        if invite["kind"] == "teacher":
            member = _membership(account, invite["org_id"], "teacher")
            _used(invite, member)
            return member.id, None
        row = {"id": uuid4(), "org_id": invite["org_id"], "invite_id": invite["id"], "account_id": account.id,
               "child_id": invite["child_id"], "relation": invite["relation"], "status": "pending",
               "decided_by": None, "decided_at": None, "created_at": signup.now()}
        store.state().join_requests[row["id"]] = row
        _notify(row)
        return None, _view(row)


def requests(user):
    with store._lock:
        rows = []
        for row in store.state().join_requests.values():
            if row["org_id"] != user.org_id or row["status"] != "pending":
                continue
            child = store.state().children[row["child_id"]]
            if user.role == "teacher" and not any(s.user_id == user.id and s.classroom_id == child.classroom_id
                    and s.is_homeroom and (s.valid_from is None or s.valid_from <= store.now().date())
                    and (s.valid_to is None or s.valid_to >= store.now().date()) for s in store.state().classroom_staff):
                continue
            rows.append(_view(row))
        return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


def decide(user, request_id, approve):
    with store._lock:
        row = store.state().join_requests.get(request_id)
        if row is None or row["org_id"] != user.org_id:
            store.deny(user)
        child = _child(user, row["child_id"])
        invite = store.state().invites[row["invite_id"]]
        rules.check_decision(row, invite, approve)
        account = store.state().accounts[row["account_id"]]
        if approve:
            if not account.is_active or account.phone != invite["phone"]:
                raise ApiError(409, "ACCOUNT_INACTIVE", "가입자 정보를 다시 확인해 주세요.")
            member = _membership(account, row["org_id"], "parent")
            if member.id not in child.guardian_ids:
                child.guardian_ids.append(member.id)
            store.state().guardian_relations[(child.id, member.id)] = row["relation"]
            _used(invite, member)
        row.update(status="approved" if approve else "rejected", decided_by=user.id, decided_at=signup.now())
        ev = _event(user.org_id, user.id, "join_approved" if approve else "join_rejected", join_request_id=str(row["id"]))
        if approve:
            notifications.create(ev, member.id, "join_approved")
        return _view(row)
