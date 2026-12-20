"""[제안] 동의와 이력을 같은 트랜잭션에서 저장해요."""

from contextlib import nullcontext

from sqlalchemy import text

from app.core.pii_fields import read_rows, read_value
from app.core import consents as rules, sms
from app.core.constants import CONSENT_CONFIRM_MESSAGE, CONSENT_VERSION
from app.core.db import transaction
from app.modules.feed.feed import record


def _agreed(connection, user):
    return dict(connection.execute(text("""
        SELECT item, agreed_at FROM user_consents
        WHERE org_id=:org AND user_id=:user AND terms_version=:version
    """), {"org": user.org_id, "user": user.id, "version": CONSENT_VERSION}).all())


def _get(connection, user):
    return rules.view(user.role, _agreed(connection, user))


def get(user):
    with transaction() as connection:
        return _get(connection, user)


def _notify_guardian(connection, user):
    """법정대리인이 동의를 표시한 것을 확인했다고 문자로 알려요(시행령 제17조의2①1호). 번호가 없는 시연 계정은 건너뛰어요."""
    phone = connection.scalar(text("""SELECT a.phone FROM users u JOIN accounts a ON a.id=u.account_id
        WHERE u.id=:user AND u.org_id=:org"""), {"user": user.id, "org": user.org_id})
    if phone:
        sms.send(read_value(phone, "accounts.phone"), CONSENT_CONFIRM_MESSAGE)
    return bool(phone)


def agree(user, items, terms_version):
    chosen = rules.validate(user, items, terms_version)
    with transaction() as connection:
        new = [item for item in chosen if connection.scalar(text("""
            INSERT INTO user_consents(org_id,user_id,item,terms_version)
            VALUES (:org,:user,:item,:version) ON CONFLICT DO NOTHING RETURNING id
        """), {"org": user.org_id, "user": user.id, "item": item, "version": terms_version}) is not None]
        if new:
            notice = {"guardian_notice": "sms"} if "child_info" in new and _notify_guardian(connection, user) else {}
            record(connection, user, "consent_agreed", items=chosen, terms_version=terms_version, **notice)
        return _get(connection, user)


def classroom(user, classroom_id, *, connection=None):
    shared = connection is not None
    with (transaction() if connection is None else nullcontext(connection)) as connection:
        org = connection.scalar(text("SELECT org_id FROM classrooms WHERE id=:id AND org_id=:org"),
                                {"id": classroom_id, "org": user.org_id})
        from app.core import scope
        from app.core.errors import ApiError
        if not shared:
            rules.check_classroom(user, classroom_id, org)
        else:
            if org != user.org_id:
                raise ApiError(404, "NOT_FOUND")
            if not scope._classroom(connection, user, classroom_id):
                raise ApiError(403, "FORBIDDEN_ROLE")
        completed = set(connection.scalars(text("""
            SELECT u.id FROM users u JOIN user_consents s ON (s.user_id,s.org_id)=(u.id,u.org_id)
            WHERE u.org_id=:org AND u.role='parent' AND s.terms_version=:version AND s.item=ANY(:items)
            GROUP BY u.id HAVING count(*)=:total
        """), {"org": user.org_id, "version": CONSENT_VERSION,
               "items": rules.required_items("parent"), "total": len(rules.required_items("parent"))}))
        children = sorted(read_rows(connection.execute(text("""
            SELECT c.id,c.display_name,
              coalesce(array_agg(g.user_id) FILTER (WHERE g.user_id IS NOT NULL),'{}') AS guardians
            FROM children c LEFT JOIN child_guardians g ON (g.child_id,g.org_id)=(c.id,c.org_id)
            WHERE c.org_id=:org AND c.classroom_id=:class
            GROUP BY c.id ORDER BY c.id
        """), {"org": user.org_id, "class": classroom_id}).mappings(), "children"), key=lambda row: (row["display_name"], row["id"]))
        return {"items": [rules.child_view(c["id"], c["display_name"], c["guardians"], completed) for c in children]}
