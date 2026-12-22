"""[TEST] 같은 얼굴 복제와 슬롯 좌표 위조를 거절해요."""
import base64
import json
from pathlib import Path
import runpy

import numpy as np
import pytest

from agents.photos import faces
from app.core import face_enrollment as rules
from app.core.errors import ApiError
from tests.integration.db.test_mt_face_enrollment import SLOTS, UNIT, detect, jpeg


def test_same_face_in_thirty_slots_fails_directions(monkeypatch):
    monkeypatch.setattr(faces, "detect", lambda _: detect(UNIT[0]))
    used, means, reason = rules.extract(SLOTS, [jpeg()] * 30)
    assert (used, len(means), reason) == (30, 0, "directions")


@pytest.mark.parametrize("change", [{"yaw": .8}, {"pitch": -.8}, {"yaw": 0., "pitch": 0.}])
def test_pose_outside_expected_slot_fails(change):
    slots = [*SLOTS[:-1], {**SLOTS[-1], **change}]
    with pytest.raises(ApiError) as caught:
        rules.validate(slots, [jpeg()] * 30)
    assert caught.value.status == 422


def test_recorded_twenty_one_children_keep_their_registration_outcomes(monkeypatch):
    source = Path(__file__).resolve().parents[2] / "data/evaluation/photos/2026-12-14_얼굴_등록_영상/enroll_shots.json"
    samples = json.loads(source.read_text())["kids"]
    ready = []
    for key, sample in samples.items():
        rows = sample["shots"]
        slots = [{"slot": r["slot"].replace(":0", "-small").replace(":1", "-large")} for r in rows]
        found = iter([detect(np.frombuffer(base64.b64decode(r["emb"]), dtype="<f2").astype(float))
                      if "emb" in r else [] for r in rows])
        monkeypatch.setattr(faces, "detect", lambda _: next(found))
        used, means, reason = rules.extract(slots, [b""] * len(rows))
        if reason is None:
            ready.append(key)
            assert used >= 20 and len(means) == 5
    assert len(samples) == 21
    assert ready == ["C4-01", "C4-03", "C4-05", "C4-09", "C4-15", "C4-18"]


def test_measurement_replay_uses_valid_slot_coordinates():
    path = Path(__file__).resolve().parents[2] / "data/evaluation/photos/2026-12-17_등록_API/measure.py"
    metadata = runpy.run_path(str(path))["slot_metadata"]
    slots = [metadata(s["slot"]) for s in SLOTS]
    assert rules.validate(slots, [jpeg()] * 30) == slots


@pytest.mark.parametrize("index,change", [(0, {"yaw": .12}), (1, {"yaw": .072}), (6, {"yaw": .1}),
    (6, {"yaw": .25}), (6, {"yaw": -.18}), (7, {"yaw": .7, "pitch": .01})])
def test_capture_radius_size_and_angle_boundaries(index, change):
    slots = [dict(s) for s in SLOTS]
    slots[index].update(change)
    with pytest.raises(ApiError):
        rules.validate(slots, [jpeg()] * 30)


def test_first_center_can_use_the_frame_that_establishes_the_baseline():
    slots = [dict(s) for s in SLOTS]
    slots[0].update(yaw=.08, pitch=.1)
    assert rules.validate(slots, [jpeg()] * 30) == slots
