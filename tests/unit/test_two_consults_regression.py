"""[TEST] 실제 AI가 나눈 한 글의 두 상담을 접수 종류와 관계없이 보존해요."""
import json
from pathlib import Path

import pytest

from app.modules.requests import requests
from app.modules.requests.supervisor import Dialogue

BODY = "[TEST] 1월 7일 친구 관계로 상담을 잡아 주세요. 식습관은 별도로 다른 날 상담을 잡고 싶어요."
ROOT = Path(__file__).resolve().parents[2]
ROWS = [json.loads(line) for line in (ROOT / "data/evaluation/결정_근거/2026-12-30/한_글의_두_상담/raw/before.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("row", ROWS, ids=lambda r: f"{r['id']}-{r['turn']}")
def test_validated_two_consultations_are_not_discarded(row):
    body = Dialogue([dict(id=1, body=BODY)])
    _, parts = requests.mixed_items(row["id"], body, row["proposal"])
    assert len(parts) == 2 and all(job == "consultation" for job, _, _ in parts)
    assert "".join(body[a:b] for _, (a, b), _ in parts).replace(" ", "") == BODY.replace(" ", "")


def test_a_quote_absent_from_the_original_is_not_split():
    proposal = dict(ROWS[0]["proposal"], items=[dict(item, quote="[TEST] 없는 문장") for item in ROWS[0]["proposal"]["items"]])
    assert requests.mixed_items("consultation", BODY, proposal)[1] == []
