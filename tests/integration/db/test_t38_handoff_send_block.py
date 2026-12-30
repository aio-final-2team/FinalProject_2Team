"""[TEST] T38 8.3 미해결 사례 X-01 한 건을 같은 알림장 번호로 끝까지 잇는다(강사님 12/29 피드백 2번).

실제 알림장 그래프(`draft_daily_notes`)를 DB 저장 길 그대로 지나게 하고, 작성 AI만 X-01처럼 같은 오류("두 그릇")를
세 번 내는 가짜로 바꾼다. 검사 AI 가짜는 그 문장을 '메모에 없는 말'로 짚는다.
이관 사유(return_limit) → 교사 확인 전 발송 요청 → HTTP 409 NOTE_BATCH_BLOCKED → 보호자 미수신을 한 알림장 번호로 확인한다.
T38_EVIDENCE_OUT 환경변수를 주면 그 폴더에 같은 내용을 JSON으로 남긴다.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

from agents.graphs.daily_note import draft_daily_notes
from app.core import users
from app.core.auth import issue_token
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.db.test_daily_notes_runner import batch, draft, notes, set_writer, teacher as teacher  # noqa: F401

CASES = Path(__file__).resolve().parents[3] / "data/evaluation/daily_note/t38_controlled_cases.json"


def x01():
    data = json.loads(CASES.read_text(encoding="utf-8"))
    return next(c for c in (data["cases"] if isinstance(data, dict) else data) if c["id"] == "X-01")


class Writer:
    """X-01: 작성 답 세 번 모두 같은 오류를 넣는다(persistent)."""

    def __init__(self, memo, injected):
        self.memo, self.injected, self.calls = memo, injected, 0

    def scoped(self, _about):
        return self

    def json(self, system, user):
        data = json.loads(user)
        if data.get("child_memo") == self.memo:
            self.calls += 1
            return dict(self.injected)
        return {"child": None, "requests": []}


class Checker:
    """메모에 없는 '두 그릇'을 짚는다. 다른 아이·다시 묻는 검사는 문제 없음."""

    def __init__(self, memo, sentence):
        self.memo, self.sentence = memo, sentence

    def scoped(self, _about):
        return self

    def json(self, system, user):
        data = json.loads(user)
        if "sentences" in data:
            return {"answers": [{"no": row["no"], "answer": False} for row in data["sentences"]]}
        if data.get("child_memo") == self.memo:
            return {"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "메모에 없는 '두 그릇'이 들어갔어요.",
                                "sentence": self.sentence}], "memo_has_other": True}
        return {"checks": [], "memo_has_other": True}


def test_x01_handoff_blocks_send_and_parent_receives_nothing(db_client, teacher, seeded_db, monkeypatch):
    case = x01()
    memo, injected = case["payload"]["children"][0]["memo"], case["injected_writer"]
    writer = Writer(memo, injected)
    set_writer(monkeypatch, lambda payload: draft_daily_notes(
        payload, writer=writer, checker=Checker(memo, injected["child"]), workers=1))
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}

    drafted = draft(db_client, teacher, child_memos=[{"child_id": str(seed.CHILD), "memo": memo}])
    assert drafted.status_code == 202, drafted.text
    listed = notes(db_client, teacher)
    target = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    kinds = [c["kind"] for c in target["open_checks"]]
    assert writer.calls == 3  # 첫 작성 + 재작성 2회
    assert target["status"] == "needs_check" and "return_limit" in kinds and "not_in_memo" in kinds

    # 다른 아이는 모두 확인하고, X-01 아이만 확인하지 않은 채 반 전체 발송을 요청한다.
    for row in listed:
        if row["id"] != target["id"]:
            ok = db_client.patch(f"{BASE}/daily-notes/{row['id']}", headers=teacher, json={
                "resolved_checks": [c["id"] for c in row["open_checks"]], "confirm": True})
            assert ok.status_code == 200, ok.text
    blocked = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "NOTE_BATCH_BLOCKED", blocked.text

    seen = db_client.get(BASE + "/daily-notes", headers=parent, params={"date": batch()["note_date"]})
    assert seen.status_code == 200, seen.text
    with seeded_db.connect() as conn:
        row = conn.execute(text("SELECT status, sent_at FROM daily_notes WHERE id=:id"), {"id": target["id"]}).mappings().one()
        sent_any = conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:i AND sent_at IS NOT NULL"),
                               {"i": target["input_id"]})
    assert [n for n in seen.json()["items"] if n["id"] == target["id"]] == []
    assert row["sent_at"] is None and sent_any == 0

    # 교사가 확인 항목을 직접 풀어야만 보낼 수 있고, 그때 보호자가 받는다.
    resolved = db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json={
        "resolved_checks": [c["id"] for c in target["open_checks"]], "confirm": True})
    assert resolved.status_code == 200, resolved.text
    sent = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200, sent.text
    after = db_client.get(BASE + "/daily-notes", headers=parent, params={"date": batch()["note_date"]}).json()
    assert [n["id"] for n in after["items"] if n["id"] == target["id"]] == [target["id"]]

    out = os.environ.get("T38_EVIDENCE_OUT")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        record = {
            "case": "X-01", "memo": memo, "injected_writer": injected, "writer_calls": writer.calls,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "note_id": target["id"], "input_id": target["input_id"], "status_after_draft": target["status"],
            "handoff": {"reason": "return_limit", "open_checks": target["open_checks"]},
            "send_before_teacher_check": {"request": {"POST": "/api/v1/daily-notes/send", **batch()},
                                          "status": blocked.status_code, "body": blocked.json()},
            "parent_before": {"GET": "/api/v1/daily-notes", "note_in_items": False, "db_sent_at": None,
                              "sent_notes_in_batch": sent_any},
            "after_teacher_resolved": {"send_status": sent.status_code, "parent_sees_note": True},
        }
        Path(out, "X-01-send-block.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
