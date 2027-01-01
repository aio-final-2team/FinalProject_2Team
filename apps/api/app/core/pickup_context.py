"""하원 글을 읽는 두 자리의 최소 맥락. 관계는 해당 아이의 등록에서만 읽어요. 아이 이름은 Door가, 보호자 이름은 여기서 가려요."""

import json

from sqlalchemy import text
from agents.ask import About
from app.core.errors import ApiError


def _relation(value):
    known = bool(value and value != "other")
    return {"relation_to_child": value if known else None, "relation_known": known}


class People:
    """이 아이 보호자의 이름을 번호 붙은 자리표로 바꿔 묻고, 답에 옮겨 적힌 자리표를 이름으로 되돌려요."""

    def __init__(self, names=()):
        ordered = sorted({name.strip() for name in names if name and len(name.strip()) > 1}, key=lambda name: (-len(name), name))
        self.marks = {name: f"⟪보호자{number}⟫" for number, name in enumerate(ordered, 1)}

    def over(self, door):
        """Door를 감싸서, 부르는 자리는 그대로 .json(지시문, 자료)로 물어요."""
        return _Marked(door, self.marks)


class _Marked:
    def __init__(self, door, marks):
        self.door, self.marks = door, marks

    def json(self, system, data):
        for name, mark in self.marks.items():
            data = data.replace(json.dumps(name, ensure_ascii=False)[1:-1], mark)
        answer = self.door.json(system, data)
        if not self.marks or not isinstance(answer, (dict, list)):
            return answer
        got = json.dumps(answer, ensure_ascii=False)
        for name, mark in self.marks.items():
            got = got.replace(mark, json.dumps(name, ensure_ascii=False)[1:-1])
        return json.loads(got)


def load(org_id, child_id, author_id, *, mode):
    """서버가 확인한 원·아이·글쓴이 ID만 받아요. 보호자 이름·연락처·로그인 ID·아이 기록·다른 집 가족은 보내지 않아요.
    (맥락, 가릴 아이 이름, 보호자 이름 자리표)를 돌려줘요. 맥락의 이름은 People.over로 감싼 Door에 물을 때 본문과 같은 자리표가 돼요."""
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
            children = conn.execute(text("SELECT id,display_name FROM children WHERE org_id=:org"), {"org": org_id}).mappings().all()
            child = next((c for c in children if c["id"] == child_id), None)
            if child is None:
                raise ApiError(404, "NOT_FOUND")
            child_name, names = child["display_name"], [c["display_name"] for c in children]
            author_name = conn.scalar(text("SELECT display_name FROM users WHERE id=:author AND org_id=:org"),
                                      {"org": org_id, "author": author_id})
            people = [dict(p) for p in conn.execute(text("""
                SELECT u.id,u.display_name AS name,g.relation FROM child_guardians g
                JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
                WHERE g.org_id=:org AND g.child_id=:child AND u.role='parent' AND u.is_active
            """), {"org": org_id, "child": child_id}).mappings()]
    author_relation = next((p["relation"] for p in people if p["id"] == author_id), None)
    data = {
        "child": {"name": child_name, "name_is_unique": names.count(child_name) == 1},
        "author": {"name": author_name, **_relation(author_relation)},
        "registered_people": [{"name": p["name"], **_relation(p["relation"])}
                              for p in sorted(people, key=lambda p: (p["relation"] or "", str(p["id"])))],
    }
    return data, About(tuple(names)), People([author_name, *(p["name"] for p in people)])
