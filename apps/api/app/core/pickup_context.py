"""하원 글을 읽는 두 자리의 최소 맥락. 관계는 해당 아이의 등록에서만 읽고, 이름은 기존 Door가 가려요."""

from sqlalchemy import text
from agents.ask import About
from app.core.errors import ApiError


def _relation(value):
    known = bool(value and value != "other")
    return {"relation_to_child": value if known else None, "relation_known": known}


def load(org_id, child_id, author_id, *, mode, include_registered_names=True):
    """서버가 확인한 원·아이·글쓴이 ID만 받아요. 연락처·로그인 ID·아이 기록·다른 집 가족은 보내지 않아요."""
    if mode == "mock":
        from app.mock import care, store

        with store._lock:
            state = store.state()
            child = state.children.get(child_id)
            if child is None or child.org_id != org_id:
                raise ApiError(404, "NOT_FOUND")
            names = [c.display_name for c in state.children.values() if c.org_id == org_id]
            author = state.users.get(author_id)
            author_name = author.display_name if author and author.org_id == org_id else None
            people = [
                {"id": p.id, "name": p.display_name, "relation": care.relation_of(child_id, p.id)}
                for p in state.users.values()
                if p.org_id == org_id and p.id in child.guardian_ids and p.is_active and p.role == "parent"
            ]
            child_name = child.display_name
    else:
        from app.core.db import transaction

        with transaction() as conn:
            children = (
                conn.execute(text("SELECT id,display_name FROM children WHERE org_id=:org"), {"org": org_id})
                .mappings()
                .all()
            )
            child = next((c for c in children if c["id"] == child_id), None)
            if child is None:
                raise ApiError(404, "NOT_FOUND")
            child_name, names = child["display_name"], [c["display_name"] for c in children]
            author_name = conn.scalar(
                text("SELECT display_name FROM users WHERE id=:author AND org_id=:org"),
                {"org": org_id, "author": author_id},
            )
            people = [
                dict(p)
                for p in conn.execute(
                    text("""
                SELECT u.id,u.display_name AS name,g.relation FROM child_guardians g
                JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
                WHERE g.org_id=:org AND g.child_id=:child AND u.role='parent' AND u.is_active
            """),
                    {"org": org_id, "child": child_id},
                ).mappings()
            ]
    author_relation = next((p["relation"] for p in people if p["id"] == author_id), None)
    ordered = sorted(people, key=lambda p: (p["name"] if include_registered_names else (p["relation"] or ""), str(p["id"])))
    data = {
        "child": {"name": child_name, "name_is_unique": names.count(child_name) == 1},
        "author": {"name": author_name, **_relation(author_relation)},
        "registered_people": [
            ({**({"name": p["name"]} if include_registered_names else {}), **_relation(p["relation"])})
            for p in ordered
        ],
    }
    # 이 아이도 가리되, context.child.name과 본문에는 같은 자리표를 써서 다른 아이와 구분해요.
    return data, About(tuple(names))
