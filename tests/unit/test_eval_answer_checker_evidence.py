"""답변 검사 비교 기준은 저장소 이력 없이 재현 가능해야 한다."""

import hashlib

from tools.eval_answer_checker_evidence import prompt_versions


def test_v05_prompt_is_frozen_from_original_revision():
    prompt = prompt_versions()["old_v0.5"]
    assert hashlib.sha256(prompt.encode()).hexdigest() == (
        "71bf47d7cafe80e968683cd6779ffa5b8190543761bb6efd7d9676ba981ffb1f"
    )
