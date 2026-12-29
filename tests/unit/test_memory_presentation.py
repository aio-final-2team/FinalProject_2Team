"""[TEST] 생성 표시를 글자 비교가 아니라 저장·조회 경로에서 붙인다."""

import json
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.memory_rules import memory_page
from app.mock import store  # store를 먼저 불러야 모의 기억과 서로 부르다 막히지 않는다
from app.mock import memories as mock
from app.modules.memories import memories as db


@pytest.mark.parametrize("reason", [None, "", "거절 이유: policy", "[TEST] 직접 쓴 사유"])
@pytest.mark.parametrize("mode", ["mock", "db", "after_commit"])
def test_rejection_origin_survives_storage(monkeypatch, reason, mode):
    store.reset()
    user = SimpleNamespace(id=uuid4(), org_id=uuid4(), role="teacher")
    card = dict(id=uuid4(), version=1)
    rows = []
    class Connection:
        def execute(self, sql, values):
            if "structured" in values:
                rows.append(values)
    connection = Connection()
    monkeypatch.setenv("LLM_MODEL_MEMORY", "")
    monkeypatch.setattr(db, "_rejection_names", lambda *args: [])
    monkeypatch.setattr(db, "transaction", lambda: nullcontext(connection))
    monkeypatch.setattr(db, "suggest_rule_after_commit", lambda *args: None)
    if mode == "mock":
        mock.remember_rejection(user, SimpleNamespace(**card), "reject", "policy", reason)
        memory, = store.state().memories.values()
        content, structured = memory.content, memory.structured
    else:
        if mode == "db":
            db.remember_rejection(connection, user, card, "reject", "policy", reason)
        else:
            db.learn_rejection(user, card, "reject", "policy", reason, [])
        saved, = rows
        content, structured = saved["content"], json.loads(saved["structured"])
    assert content == (reason or "거절 이유: policy")
    expected = dict(decision="reject", card_version=1)
    if not reason:
        expected["reason_generated"] = True
    assert structured == expected


def test_only_the_server_rule_title_is_marked_generated():
    at = datetime.now(timezone.utc)
    rule = dict(id=uuid4(), reason_code="policy", rule_text="[TEST] 간단히 안내해요", rule_json={},
                status="active", created_at=at)
    saved = dict(id=uuid4(), question="개별 답변 규칙", answer="[TEST] 승인한 답", status="active", approved_at=at)
    result = memory_page([], [saved], [rule], None, 1, 100, "-created_at")
    rows = {row["kind"]: row for row in result["items"]}
    assert rows["rule"]["title_generated"] is True
    assert rows["saved_answer"].get("title_generated", False) is False
    assert rows["saved_answer"]["title"] == "개별 답변 규칙"
