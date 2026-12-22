"""[TEST] 원문이 들어올 수 있는 값과 계측 실패를 분리한다."""

from dataclasses import replace
from uuid import uuid4

from agents.graphs import daily_note
from app.core import config
from app.modules.daily_notes.audit import Batch
from app.modules.photos import audit

PRIVATE = "[TEST] 기록에서 제외할 문장"


def test_untrusted_checker_fields_are_not_codes():
    class Model:
        def json(self, system, user):
            assert "safety_omissions" in system
            return {"checks": [{"kind": "비공개문장", "problem": PRIVATE, "action": PRIVATE}],
                    "safety_omissions": ["accident", PRIVATE]}

    data = Batch(dict(input_id=str(uuid4()), note_date="2026-11-30", activities=PRIVATE), uuid4())
    issues = []
    data.issues = issues.extend
    found, _ = daily_note.review(Model(), data, dict(child_id=str(uuid4()), display_name="[TEST] 아이"), [])
    assert found[0]["problem"] == PRIVATE
    assert issues == ["sensitive", "safety_unassessed"] and PRIVATE not in str(issues)


def test_only_first_three_ids_and_scores_are_kept(monkeypatch):
    monkeypatch.setattr(audit, "_analysis", lambda *_: {"bands": None})
    child = uuid4()
    valid = dict(child_id=str(child), percent=70, embedding=PRIVATE)
    items = [valid, dict(valid, child_id=PRIVATE), dict(valid, percent=True), valid]
    face = dict(id=uuid4(), candidates=items, decision="auto", child_id=child, decided_by=None)
    result = audit.decision(None, {}, face, None)
    assert result["top_k"] == [dict(child_id=str(child), percent=70)]
    assert result["corrected"] and not result["outside"] and result["cosine_band"] is None
    assert PRIVATE not in str(result)


def test_photo_failure_write_does_not_raise(monkeypatch, caplog):
    def fail(*args):
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    monkeypatch.setattr(audit, "write", fail)
    audit.failed(uuid4(), OSError(PRIVATE))
    assert "step=failed" in caplog.text and "error_type=RuntimeError" in caplog.text and PRIVATE not in caplog.text
