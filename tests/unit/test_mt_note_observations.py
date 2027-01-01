"""[TEST] 모델·검토·재추출의 분모와 본문 비노출을 함께 확인한다."""

from uuid import uuid4

import numpy as np

from agents.photos import decide, faces
from app.core import class_photos, note_activities

PRIVATE = "[TEST] 안내문 비공개"


def test_detection_and_current_class_filter(monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    monkeypatch.setattr(faces, "fixture_faces", lambda _: [faces.Face([0, 0, 1, 1], .9, np.ones(2))])
    found = faces.detect(PRIVATE.encode())
    assert any("backend=fixture" in m and "elapsed_ms=" in m and "face_count=1" in m and "detection_size=" in m
               for m in caplog.messages)
    a, b = uuid4(), uuid4()
    class Model:
        def probabilities(self, embedding):
            return {a: .55, b: .45}
    monkeypatch.setattr(decide, "get_model", lambda *args: Model())
    # [TEST] 원 전체 1등(a)이 다른 반이면 반 안에서 다시 나누지 않고 자동으로도 붙이지 않아요.
    assert decide.decide(found, uuid4(), {b: [[.5, .5]]}, [b], [a, b])[0]["child_id"] is None
    assert any("recalculated=False" in m and "compared_count=1" in m and "top1_mismatch_count=1" in m
               for m in caplog.messages)
    caplog.clear()
    # [TEST] 1등이 반 안이면 반 아이끼리 다시 나눈 값으로 붙이고 재계산으로 남겨요.
    class Inside:
        def probabilities(self, embedding):
            return {a: .45, b: .55}
    monkeypatch.setattr(decide, "get_model", lambda *args: Inside())
    assert decide.decide(found, uuid4(), {b: [[.5, .5]]}, [b], [a, b])[0]["child_id"] == b
    assert any("recalculated=True" in m and "top1_mismatch_count=0" in m for m in caplog.messages)
    assert PRIVATE not in caplog.text


def test_reread_overlap(monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setattr(faces, "detect", lambda _: [faces.Face([0, 0, 2, 2], .9, np.ones(2))])
    assert class_photos.face_embedding(PRIVATE.encode(), [0, 0, 2, 2])
    assert class_photos.face_embedding(PRIVATE.encode(), [1, 1, 3, 3]) is None
    assert any("overlap_band=" in m and "result=ok" in m for m in caplog.messages)
    assert any("skip_code=low_overlap" in m for m in caplog.messages)
    assert PRIVATE not in caplog.text and "[0, 0" not in caplog.text


def test_candidate_note_leak_before_removing_guidance(caplog):
    caplog.set_level("INFO")
    raw = dict(title=PRIVATE, text=PRIVATE, check_note=PRIVATE, sources=["teacher_text"], confirmed=True,
               photo_ids=[], cover_photo_id=None)
    result = note_activities.normalize_suggestions(
        {"activities": [raw, dict(raw, text="학부모용 문장")]}, {"photo_ids": [], "teacher_text": PRIVATE})
    assert all(item.check_note is None for item in result.activities)
    assert any("checked_count=2" in m and "leaked_check_note_count=1" in m for m in caplog.messages)
    assert PRIVATE not in caplog.text


def test_resolution_is_scoped_to_request_and_handles_removed_rows():
    from app.modules.daily_notes.audit import resolution

    def note(*values):
        return {"content": {"items": [dict(key="pickup", value=v, source={"request_id": str(i)})
                                      for i, v in enumerate(values)]}}

    check = dict(item_key="pickup", request_id="1")
    old = note("other", PRIVATE)
    results = [resolution(check, old, n) for n in [note("changed", PRIVATE), note("other", "changed"), note("other")]]
    assert results == ["keep", "edit", "remove"] and PRIVATE not in str(results)


def test_pickup_time_inputs_are_not_extra_times(monkeypatch):
    from app.api.schemas.requests import CareDecisionIn
    from app.modules.daily_notes import audit

    body = CareDecisionIn(decision="complete", version=1, result_line="오후 4시 5분 " + PRIVATE)
    request = dict(type="pickup", id=uuid4(), body=PRIVATE, care_detail={"pickup_time": "16:00"})
    done = audit.completion(request, request["care_detail"], body)
    assert done == dict(missing_requested_time=False, empty_result=False, unexpected_time_count=0)
    monkeypatch.setattr(audit, "care_lines", lambda _: [{"value": "오후 4시 7분 " + PRIVATE}])
    done = audit.completion(request, request["care_detail"], body)
    assert done["unexpected_time_count"] == 1 and PRIVATE not in str(done)


def test_missing_pickup_and_removed_medication_counts():
    from app.modules.daily_notes import audit

    note = dict(child_id=1, content=dict(items=[dict(key="medication", value=PRIVATE, source=dict(request_id="a"))]))
    counts = audit.care_counts(note, {1: {"a": ("medication", []), "b": ("pickup", [PRIVATE])}})
    assert counts == dict(care_checked=2, medication_mismatch=1, pickup_mismatch=1)
    assert PRIVATE not in str(counts)


def test_recheck_and_class_recalculation_are_distinct_samples(caplog):
    from agents.photos import audit as agent_audit
    from app.modules.photos import audit

    caplog.set_level("INFO")
    audit.blur(200)
    audit.blur(200, extra_blur=True, timeout=False)
    audit.blur(200, timeout=True)
    agent_audit.compare({PRIVATE: .7, "b": .3}, [("b", 1)], recalculated=True)
    assert "rechecked=False extra_blur=None timeout=None" in caplog.messages[0]
    assert "rechecked=True extra_blur=True timeout=False" in caplog.messages[1]
    assert "rechecked=True extra_blur=None timeout=True" in caplog.messages[2]
    assert "recalculated=True compared_count=1 top1_mismatch_count=1" in caplog.messages[3]
    assert PRIVATE not in caplog.text
