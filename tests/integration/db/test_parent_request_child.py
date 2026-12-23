"""[TEST] 학부모 요청 목록·상세가 어느 아이의 요청인지 알려 준다. 형제 요청이 한 칸에 섞이지 않게 한다."""

from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_cards import BASE, auth


def test_siblings_requests_carry_their_own_child(db_client, seeded_db):
    with seeded_db.begin() as conn:
        conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:o,:c,:u,'mother')"),
                     dict(o=seed.ORG, c=seed.CHILD_OTHER, u=seed.PARENT))
        names = dict(conn.execute(text("SELECT id::text,display_name FROM children WHERE id IN (:a,:b)"),
                                  dict(a=seed.CHILD, b=seed.CHILD_OTHER)).all())
        made = {}
        for child in (seed.CHILD, seed.CHILD_OTHER):
            made[str(conn.scalar(text("""
                INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,title,status)
                SELECT org_id,classroom_id,id,:u,gen_random_uuid(),'medication','[TEST] 약 먹여 주세요','[TEST] 투약','received'
                FROM children WHERE id=:c RETURNING id"""), dict(u=seed.PARENT, c=child)))] = str(child)
    items = db_client.get(BASE + "/requests?size=100", headers=auth(seed.PARENT)).json()["items"]
    shown = {i["id"]: (i["child_id"], i["child_name"]) for i in items if i["id"] in made}
    assert shown == {rid: (child, names[child]) for rid, child in made.items()}
    for rid, child in made.items():
        request = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["request"]
        assert (request["child_id"], request["child_name"]) == (child, names[child])
