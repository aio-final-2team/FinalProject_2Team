"""[TEST] 열린 글 종류마다 원장이 말을 남겨 보고, 저장됐는지와 담임이 보는지 적어요.

저장소 맨 위에서: DATA_BACKEND=mock python -m pytest -q -s data/evaluation/결정_근거/2026-12-30/원장_한마디/measure.py
"""
import pytest

from app.mock import store
from tests.integration.api.conftest import *  # noqa: F403  시험 계정과 모의 서버
from tests.integration.api.helpers import BASE, decision
from tests.integration.api.test_cards import create, detail

NOTE = "[TEST] 오늘 중에 확인 부탁드려요."


def hold(client, teacher, cid):
    assert decision(client, teacher, cid, "hold", hold_until="2027-01-04", reason_text="[TEST] 확인 뒤 답할게요").status_code == 200


def unassign(client, teacher, cid):
    card = next(c for c in store.state().cards.values() if str(c.id) == cid)
    card.assignee_id, card.status = None, "unassigned"


def report(client, teacher, cid):
    return decision(client, teacher, cid, "escalate").json()["next_card_id"]


CASES = [("문의 답장", "inquiry", None), ("민원 답장", "complaint", None), ("상담 시간", "consultation", None),
         ("미뤄 둔 글", "inquiry", hold), ("담당 없는 글", "inquiry", unassign), ("원장 보고", "inquiry", report)]


@pytest.mark.parametrize("name,type,step", CASES, ids=[c[0] for c in CASES])
def test_measure(client, parent, teacher, director, name, type, step):
    _, cid = create(client, parent, teacher, type=type)
    target = (step and step(client, teacher, cid)) or cid
    res = client.post(f"{BASE}/cards/{target}/instructions", headers=director,
                      json=dict(version=detail(client, director, target)["card"]["version"], instruction=NOTE))
    seen = (detail(client, director, cid)["director_instruction"] or {}).get("text") == NOTE
    print(f"\n[TEST] {name} | 응답 {res.status_code} | 글에 말이 보임 {'O' if seen else 'X'}")
