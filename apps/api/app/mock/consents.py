"""[제안] 동의 기록은 최초 시각을 유지하고 약관 판별로 보관해요. 선택 동의는 언제든 끌 수 있어요."""

from app.core import consents as rules, sms
from app.core.constants import CONSENT_CONFIRM_MESSAGE, CONSENT_VERSION
from app.mock import store
from app.mock.feed import record


def _agreed(user):
    return {item: at for (org, uid, item, version), at in store.state().consents.items()
            if (org, uid, version) == (user.org_id, user.id, CONSENT_VERSION)}


def get(user):
    with store._lock:
        return rules.view(user.role, _agreed(user))


def _notify_guardian(user):
    """법정대리인이 동의를 표시한 것을 확인했다고 문자로 알려요(시행령 제17조의2①1호). 번호가 없는 시연 계정은 건너뛰어요."""
    state = store.state()
    account = state.accounts.get(state.users[user.id].account_id)
    if account is None or not account.phone:
        return False
    sms.send(account.phone, CONSENT_CONFIRM_MESSAGE)
    return True


def agree(user, items, terms_version):
    with store._lock:
        chosen = rules.validate(user, items, terms_version, _agreed(user))
        agreed_at = store.now()
        new = [item for item in chosen if (user.org_id, user.id, item, terms_version) not in store.state().consents]
        for item in new:
            store.state().consents[(user.org_id, user.id, item, terms_version)] = agreed_at
        if new:
            notice = {"guardian_notice": "sms"} if "child_info" in new and _notify_guardian(user) else {}
            record(user, "consent_agreed", items=chosen, terms_version=terms_version, **notice)
        return get(user)


def withdraw(user, item):
    rules.check_withdraw(user, item)
    with store._lock:
        if store.state().consents.pop((user.org_id, user.id, item, CONSENT_VERSION), None) is not None:
            record(user, "consent_withdrawn", item=item, terms_version=CONSENT_VERSION)
        return get(user)


def classroom(user, classroom_id):
    with store._lock:
        state = store.state()
        row = state.classrooms.get(classroom_id)
        rules.check_classroom(user, classroom_id, row.org_id if row else None)
        completed = {u.id for u in state.users.values() if u.org_id == user.org_id and u.role == "parent"
                     and get(u)["complete"]}
        return {"items": [rules.child_view(c.id, c.display_name, c.guardian_ids, completed)
                          for c in sorted(state.children.values(), key=lambda c: (c.display_name, c.id))
                          if c.org_id == user.org_id and c.classroom_id == classroom_id]}
