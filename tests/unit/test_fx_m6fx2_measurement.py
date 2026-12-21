"""[TEST] 정정 후보는 발송본 대신 담임용 최신 정정 상세를 측정한다."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from app.core import users
from app.modules.daily_notes import notes
from tools.eval_compare import real


class Rows(list):
    def mappings(self):
        return self


def test_measurement_reads_revision_instead_of_sent_content(monkeypatch):
    child, rid, teacher_id = uuid4(), uuid4(), uuid4()
    teacher = SimpleNamespace(id=teacher_id)
    dispatch = SimpleNamespace(id=uuid4(), source_id=str(uuid4()), role="note", work_type="daily_note", status="done")
    row = SimpleNamespace(id=rid, kind="daily_note", purpose="daily_note_revision", payload={}, draft=None,
                          note={"items": [{"key": "day", "value": "[TEST] 옛 발송본"}]}, child_id=child,
                          consultation=None, request_id=None, public_status=None, status="pending",
                          classroom_id=uuid4(), assignee_id=teacher_id)
    conn = Mock()

    def execute(query, params):
        query = str(query)
        if "FROM agent_reviews" in query:
            return Rows([row])
        return Rows([dispatch]) if "FROM agent_dispatch d" in query else Rows()

    conn.execute.side_effect = execute
    content = {"items": [{"key": "day", "value": "[TEST] 새 활동 소식"}]}
    monkeypatch.setattr(users, "get_user", lambda key: teacher if key == teacher_id else None)
    monkeypatch.setattr(notes, "revision", Mock(return_value=dict(version=3, daily_note_id=uuid4(), content=content)))
    step = dict(sources=[], classifications={}, dispatches=[], handoffs=[], holds=[], escalations=[], reports=[], cards=[])
    real._read(conn, step, SimpleNamespace(id="[TEST]", version=1), [], str(child), real._Staff())
    assert step["cards"][0]["draft"]["content"] == content
    notes.revision.assert_called_once_with(teacher, rid)
