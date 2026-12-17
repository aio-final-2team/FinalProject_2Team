"""실제 리허설 흐름의 반환 자료는 유지하고 콘솔에는 인원·상태만 남긴다."""

from datetime import datetime

from app.core.schedule import KST
from db.seeds.demo import seed_demo
from tools.rehearse_daily_note import EDITED_LINE, rehearse


def test_rehearsal_console_omits_names_and_child_memo(db_client, seeded_db):
    with seeded_db.begin() as connection:
        seed_demo(connection, refresh_note_requests=True)
    output = []
    summary = rehearse(db_client, "teacher01", "demo1234", datetime.now(KST).date().isoformat(), out=output.append)
    assert summary["sent_count"] == 20
    assert summary["parent_child_lines"] == [EDITED_LINE]
    names = set(summary["flagged"]) | set(summary["blocked"]) | {name for name, _ in summary["parent_notes"]}
    rendered = "\n".join(output)
    assert all(name not in rendered for name in names)
    assert EDITED_LINE not in rendered
    assert "담임 로그인 완료" in rendered and "보호자 확인" in rendered
    assert "NOTE_BATCH_BLOCKED" in rendered and "sent_count=20" in rendered
    assert "확인 카드 done" in rendered and "unknown" not in rendered
