"""[TEST] 확인을 기다리는 까닭이 빠짐없이, 내부 값 없이 선생님 화면까지 가는지 확인한다."""

import json

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from app.modules.orchestration.interfaces import HoldCode
from tests.integration.api.test_a_review_api import URL, mode as mode, prepare


def change(rid, *, payload=None, hold=None):
    """검토 한 건의 저장된 요지와 보류 사유만 바꾼다."""
    if backend.users is store:
        row = store.state().agent_reviews[rid]
        if payload is not None:
            row["payload"] = payload
        if hold:
            row["holds"] = {code: {"reason": hold} for code in row["holds"]}
        return
    with transaction() as conn:
        if payload is not None:
            conn.execute(text("UPDATE agent_reviews SET payload=CAST(:p AS jsonb) WHERE id=:id"),
                         dict(p=json.dumps(payload), id=rid))
        if hold:
            conn.execute(text("UPDATE agent_holds SET reason=:reason WHERE dispatch_id="
                              "(SELECT dispatch_id FROM agent_reviews WHERE id=:id)"), dict(reason=hold, id=rid))


def only(client, actor):
    item, = client.get(URL, headers=actor).json()["items"]
    return item


@pytest.mark.parametrize(("kind", "work", "payload", "note"), [
    ("needs_info", "medication", {"text": "투약 요청에서 투약 시간 칸이 비어 있어요."}, "투약 요청에서 투약 시간 칸이 비어 있어요."),
    ("needs_info", "pickup", {"text": "[TEST] 보호자 글 할머니 세 시", "reason": "귀가 인계자와 시각 확인이 필요해요."},
     "귀가 인계자와 시각 확인이 필요해요."),
    ("reply_draft", "inquiry", {"text": "[TEST] 보호자에게 갈 답장 초안"}, None),
    ("consult_slots", "consultation", {}, None),
])
def test_teacher_gets_the_written_reason_only(client, teacher, mode, kind, work, payload, note):
    rid = prepare(work, kind)
    change(rid, payload=payload)
    assert only(client, teacher).get("reason_note") == note


def test_coded_holds_stay_out_and_written_holds_come_in(client, teacher, mode):
    rid = prepare("inquiry", "reply_draft", HoldCode.TOOL_FAILURE)
    change(rid, hold="도구 장애: documents")
    assert "reason_note" not in only(client, teacher)
    if mode == "mock":
        store.state().agent_reviews.clear()
    else:
        with transaction() as conn:
            conn.execute(text("DELETE FROM agent_reviews WHERE id=:id"), dict(id=rid))
    rid = prepare("inquiry", "reply_draft", HoldCode.HUMAN_ONLY)
    change(rid, hold="[TEST] 환불 금액은 원에서 정해야 해요. 010-1234-5678")
    assert only(client, teacher)["reason_note"] == "[TEST] 환불 금액은 원에서 정해야 해요. [전화번호]"


def test_director_sees_the_summary_without_hold_codes(client, director, mode):
    rid = prepare("inquiry", "director_report", HoldCode.OUT_OF_SCOPE)
    change(rid, payload={"summary": "범위 밖 요청: payment / 반복 민원 / [TEST] 원장님이 정할 일이에요"},
           hold="범위 밖 요청: payment")
    assert only(client, director)["reason_note"] == "반복 민원\n[TEST] 원장님이 정할 일이에요"


def test_other_child_name_is_masked(client, teacher, mode):
    if mode == "mock":
        pytest.skip("모의 저장소의 사유는 정해진 문장뿐이에요")
    rid = prepare("inquiry", "reply_draft", HoldCode.HUMAN_ONLY)
    with transaction() as conn:
        own, other = conn.execute(text("""
            SELECT id,display_name FROM children WHERE org_id=:org ORDER BY (id=:child) DESC,id LIMIT 2
        """), dict(org=seed.ORG, child=seed.CHILD)).all()
        conn.execute(text("UPDATE agent_reviews SET child_id=:child WHERE id=:id"), dict(child=own.id, id=rid))
    change(rid, hold=f"{own.display_name}와 {other.display_name}가 다툰 일이라 선생님이 정해야 해요")
    note = only(client, teacher)["reason_note"]
    assert own.display_name in note and other.display_name not in note
