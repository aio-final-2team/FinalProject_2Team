"""[TEST] 담당이 바뀐 글은 지금 담당만 '선생님 차례'로 보고, AI가 멈춘 글도 선생님이 보류할 수 있어요."""

from datetime import datetime, timedelta

from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from tests.integration.api.helpers import err
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_fx_qa_h3 import held
from tests.integration.db.test_pr2fix_a import reassign


def _turn(client, actor, cid, bucket="needs_review"):
    body = client.get(f"{BASE}/cards?filter={bucket}&size=50", headers=auth(actor)).json()
    return any(item["id"] == str(cid) for item in body["items"])


def test_reassigned_card_leaves_old_teacher_turn(db_client, seeded_db):
    _, (cid,), _ = prepare(seeded_db)
    assert _turn(db_client, seed.TEACHER, cid)
    reassign(db_client, cid)
    # 옛 담임은 반 글이라 계속 보지만 '선생님 차례'가 아니라 '대기 중'에서 봐요.
    assert not _turn(db_client, seed.TEACHER, cid)
    assert _turn(db_client, seed.TEACHER, cid, "in_progress")
    assert _turn(db_client, seed.TEACHER_OTHER, cid)
    old = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["card"]
    new = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER_OTHER)).json()["card"]
    director = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.DIRECTOR)).json()["card"]
    assert old["assignee"]["id"] == new["assignee"]["id"] == str(seed.TEACHER_OTHER)
    assert (old["my_turn"], new["my_turn"], director["my_turn"]) == (False, True, True)
    err(decide(db_client, cid, "edit_approve", 2, edited_content={"text": "[TEST] 옛 담임 답"}), 403, "FORBIDDEN_ROLE")
    assert decide(db_client, cid, "approve", 2, actor=seed.TEACHER_OTHER).status_code == 200


def test_teacher_can_hold_and_resume_card_ai_stopped(db_client, seeded_db):
    _, cid, hid = held(seeded_db)
    until = str(datetime.now(KST).date() + timedelta(days=1))
    response = decide(db_client, cid, "hold", 1, reason_text="[TEST] 자료를 찾고 있어요", hold_until=until)
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "on_hold"
    assert _turn(db_client, seed.TEACHER, cid, "on_hold")
    resumed = decide(db_client, cid, "resume", 2)
    assert resumed.status_code == 200, resumed.text
    with seeded_db.connect() as conn:
        # 보류·재개는 근거를 채우지 않아요. 고친 답을 보낼 때 풀려요.
        assert conn.scalar(text("SELECT released_at FROM agent_holds WHERE id=:id"), dict(id=hid)) is None
    sent = decide(db_client, cid, "edit_approve", 3, edited_content={"text": "[TEST] 확인한 답이에요."})
    assert sent.status_code == 200, sent.text
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE id=:id"), dict(id=hid)) == seed.TEACHER
