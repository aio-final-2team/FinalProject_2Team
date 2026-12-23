"""[TEST] 비교용 기준의 경계와 현재 서버와의 일치를 검사해요."""
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from agents.photos import faces
from app.core import face_enrollment as rules


@pytest.fixture
def comparison():
    path = Path(__file__).resolve().parents[2] / "data/evaluation/photos/2026-12-17_등록_기준비교/measure.py"
    spec = importlib.util.spec_from_file_location("mt_face_criteria", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rows(count, directions):
    vector = np.eye(1, 512)[0]
    return [("center", vector)] * 6 + [(f"{3 * (i % directions)}-small",
            (vector + np.eye(1, 512, k=100 + i % directions)[0] * .5) / np.hypot(1, .5)) for i in range(count - 6)]


def test_fifteen_images_and_three_direction_groups(comparison):
    sample = rows(15, 3)
    assert comparison.select(sample, [], min_images=20, min_directions=4)[2] == "insufficient"
    used, means, reason = comparison.select(sample, [], min_images=15, min_directions=3)
    assert (used, len(means), reason) == (15, 4, None)
    assert comparison.select(sample[:-1], [], min_images=15, min_directions=3)[2] == "insufficient"
    assert comparison.select(rows(20, 2), [], min_images=15, min_directions=3)[2] == "directions"


def test_no_minimum_keeps_only_present_groups_but_requires_front(comparison):
    used, means, reason = comparison.select(rows(7, 1), [], min_images=0, min_directions=0)
    assert (used, len(means), reason) == (7, 2, None)
    assert len(comparison.select(rows(6, 1), [], min_images=0, min_directions=0)[1]) == 1
    assert comparison.select(rows(20, 4)[6:], [], min_images=0, min_directions=0)[2] == "insufficient"


def test_shared_filter_and_existing_child_check_are_retained(comparison):
    sample = rows(15, 3)
    other = np.eye(1, 512, k=1)[0]
    invalid = [("3-small", np.zeros(512)), ("6-small", np.full(512, np.nan)), ("9-small", other)]
    used, means, reason = comparison.select(sample + invalid, [], min_images=15, min_directions=3)
    assert (used, len(means), reason) == (15, 4, None)
    used, means, reason = comparison.select(sample, [other], min_images=15, min_directions=3)
    assert (used, len(means), reason) == (15, 0, "mismatch")


@pytest.mark.parametrize("count,directions", [(30, 4), (15, 3), (20, 3)])
def test_current_comparison_matches_product_extract(comparison, monkeypatch, count, directions):
    sample = rows(count, directions)
    found = iter([faces.Face([], .99, v) for _, v in sample])
    monkeypatch.setattr(faces, "detect", lambda _: [next(found)])
    expected_used, expected_means, expected_reason = rules.extract([{"slot": s} for s, _ in sample], [b""] * count)
    used, means, reason = comparison.select(sample, [], min_images=20, min_directions=4)
    assert (used, len(means), reason) == (expected_used, len(expected_means), expected_reason)
    assert all(np.allclose(a, b) for a, b in zip(means, expected_means))
