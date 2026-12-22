import json
from types import SimpleNamespace
from app.core.feed import neighborhood_view, comment_view

post = dict(id=1, body="[TEST]", created_at=1, org_id="가람")
assert neighborhood_view(post, "가람", [])["author_label"] == "가람 학부모"
rows = []
for org in ("가람", "누리"):
    comment = dict(id=2, post_id=1, author_id=3, org_id=org, body="[TEST]", created_at=2)
    for actor, role, home, uid in (("작성자","parent",org,3),("가람 보호자","parent","가람",4),
                                   ("누리 보호자","parent","누리",5),("가람 원장","director","가람",6),
                                   ("누리 원장","director","누리",7)):
        user = SimpleNamespace(role=role, org_id=home, id=uid)
        out = comment_view(user, post, comment, "가명", org)
        assert out["author_label"] == ("가명" if org == home else org+" 학부모")
        assert out["can_delete"] == (actor in ("작성자","가람 원장"))
        rows.append([org,actor,out["author_label"],out["can_delete"]])
print(json.dumps(dict(post="가람 학부모",columns=["댓글 원","조회자","표시","삭제 가능"],cases=rows),ensure_ascii=False,indent=2))
