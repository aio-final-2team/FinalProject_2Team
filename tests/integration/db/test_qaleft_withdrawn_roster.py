"""[TEST] 퇴소는 현재 명단·초안·발송 대상을 끝내고 이미 보낸 기록은 보존해요."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.maintenance.withdraw_child import run
from app.mock import seed
from app.modules.daily_notes import notes, runner


def test_withdrawn_child_leaves_active_roster_and_notes_but_keeps_sent_history(seeded_db):
    today, yesterday = datetime.now(KST).date(), datetime.now(KST).date() - timedelta(days=1)
    iid, old_iid, nid, old_nid = (uuid4() for _ in range(4))
    values = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, other=seed.demo_id("503"),
                  teacher=seed.TEACHER, day=today, old=yesterday, iid=iid, old_iid=old_iid, nid=nid, old_nid=old_nid,
                  content=json.dumps({"items": [{"key": "day", "label": "오늘 하루", "value": "[TEST] 놀이", "source": {"type": "teacher_input"}}]}))
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,author_id,draft_status,supplies)
            VALUES (:iid,:org,:room,:day,:teacher,'succeeded',''),(:old_iid,:org,:room,:old,:teacher,'succeeded','')"""), values)
        conn.execute(text("""INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,content,confirmed_by,confirmed_at,sent_at)
            VALUES (:nid,:org,:iid,:child,:day,'needs_check',CAST(:content AS jsonb),NULL,NULL,NULL),
                   (:old_nid,:org,:old_iid,:child,:old,'sent',CAST(:content AS jsonb),:teacher,now(),now())"""), values)
        conn.execute(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,confirmed_by,confirmed_at)
            VALUES (:org,:iid,:other,:day,'ready',CAST(:content AS jsonb),:teacher,now())"""), values)
        run(conn, seed.CHILD)
    user = users.get_user(seed.TEACHER)
    roster = notes.classroom_children(user, seed.CLASS_STAR)["items"]
    assert seed.CHILD not in {r["id"] for r in roster}
    with seeded_db.connect() as conn:
        assert str(seed.CHILD) not in runner.target_child_ids(conn, dict(org_id=seed.ORG, classroom_id=seed.CLASS_STAR))
        assert seed.CHILD not in {c["child_id"] for c in notes.batch_view(conn, iid, seed.ORG)["children"]}
    current = notes.list_notes(user, today, seed.CLASS_STAR, 1, 100, "created_at")
    assert current["total"] == 1 and all(n["child_id"] != seed.CHILD for n in current["items"])
    history = notes.list_notes(user, yesterday, seed.CLASS_STAR, 1, 100, "created_at")
    assert [n["id"] for n in history["items"]] == [old_nid]
    # 남은 반 아이 초안을 준비하면 퇴소 아이의 옛 초안이 발송을 막지 않아야 해요.
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,confirmed_by,confirmed_at)
            SELECT org_id,:iid,id,:day,'ready',CAST(:content AS jsonb),:teacher,now() FROM children
            WHERE org_id=:org AND classroom_id=:room AND withdrawn_at IS NULL
            ON CONFLICT DO NOTHING"""), values)
    assert notes.send(user, SimpleNamespace(classroom_id=seed.CLASS_STAR, note_date=today))["sent_count"] == len(roster)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM daily_notes WHERE id=:id"), {"id": nid}) == "needs_check"
