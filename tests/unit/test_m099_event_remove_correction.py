"""[TEST] M099(unit): 내린 일정의 event_check는 정정 초안을 저장하지 않고 배정을 마친다."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.modules.documents import correction_jobs as jobs, reply_service as reply


def test_run_skips_saving_review_for_cancelled_check(monkeypatch):
    check = dict(
        id=uuid4(),
        choice="new",
        resolved_at=datetime.now(),
        conflicts=[dict(what="특별방학", cancelled=True)],
        facts=[
            dict(side="old", value="1월 7일(목) 휴원", document_id=str(uuid4())),
            dict(side="new", value="1월 7일(목) ~ 1월 11일(월) 휴원", document_id=str(uuid4())),
        ],
    )
    row = dict(org_id=uuid4(), id=uuid4(), seq=1)
    conn, saved, completed = MagicMock(), [], []

    class Tx:
        def __enter__(self):
            return conn

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(jobs, "transaction", Tx)
    monkeypatch.setattr(jobs, "_check", lambda *args, lock=False: check)
    monkeypatch.setattr(reply, "correction_text", lambda **kw: "정정 안내문")
    monkeypatch.setattr(jobs.cards, "save_review", lambda *args: saved.append(args))
    monkeypatch.setattr(jobs.store, "complete", lambda c, o, cl, result: completed.append(result))

    jobs.run(row, SimpleNamespace())
    assert saved == []
    assert len(completed) == 1
    assert completed[0].cards == ()
