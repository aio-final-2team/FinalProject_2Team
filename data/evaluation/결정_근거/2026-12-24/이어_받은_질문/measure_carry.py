"""[TEST] 측정용(커밋 안 함): 실제 작성·검사 AI가 이어 받은 돌봄 질문을 원장님 지시로 답하는지."""
import json
import os
from uuid import uuid4

import pytest

from app.core import users
from app.mock import seed
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import run_all
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_reply_carry import CARE, INSTRUCTION, SHOES, VACATION, Planner, _detail, _open_cards

OUT = os.getenv("OUT", "/root/tmp/yc_reply_measure/runs.jsonl")


@pytest.mark.parametrize("n", range(int(os.getenv("RUNS", "3"))))
def test_measure(db_client, seeded_db, n):
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(seeded_db, rid, Planner(VACATION, CARE.strip()))
    vacation, care = _open_cards(seeded_db, rid)
    assert decide(db_client, vacation["id"], "edit_approve", vacation["version"],
                  edited_content={"text": "[TEST] 12/26부터 방학이에요. 돌봄은 확인해서 따로 알려 드릴게요."}).status_code == 200
    report = decide(db_client, care["id"], "escalate", care["version"]).json()["next_card_id"]
    assert db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=1, instruction=INSTRUCTION)).status_code == 200
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": SHOES}).status_code == 201
    run_all(seeded_db, rid, Planner(SHOES))
    rows = []
    for card in _open_cards(seeded_db, rid):
        d = _detail(db_client, card["id"])
        rows.append(dict(span=[card["evidence_start"], card["evidence_end"]], text=d["card"]["draft"].get("text"),
                         passed=(d["card"]["check_result"] or {}).get("passed"), warnings=d["warnings"],
                         evidence=[e["location"] for e in d["evidence"]],
                         instruction=bool(d["director_instruction"]), check=d["card"]["check_result"],
                         flags={k: d["card"]["draft"].get(k) for k in ("no_evidence", "partial", "conflict", "teacher_note")}))
    with open(OUT, "a") as f:
        f.write(json.dumps(dict(run=n, cards=rows), ensure_ascii=False) + "\n")
