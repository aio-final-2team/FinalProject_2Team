"""[TEST] 접수 AI가 멈춰 코드가 민감한 것으로 맡은 글은 카드가 진짜 까닭(AI 멈춤)을 말한다."""

import json

from agents.llm import ModelError
from tests.integration.db.test_a_reply import run_all, start
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_replies import split
from app.api.schemas.actions import DecisionIn
from app.core import users
from app.mock import seed
from app.modules.cards import cards as decisions
from app.modules.requests import commands
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_request_lock_timeout import cards_of

QUESTION = "[TEST] 개학날은 몇 시까지 보내면 돼요?"
NEXT = "[TEST] 그럼 버스도 그날부터 다시 와요?"
DOWN = ModelError("[TEST] 한도 초과")
# 실제 접수 AI처럼 글 전체 칸도 답한다.
CODES = dict(topic_key="other", urgency="normal", risk_level="normal", intent="ask", out_of_scope_kind=None)


def sensitive(quote):
    return split(dict(work_type="inquiry", quote=quote, child_info="other", **CODES), child_info="other", **CODES)


def last_issues(engine, rid):
    card = [c for c in cards_of(engine, rid) if c["kind"] == "reply_draft"][-1]
    assert not card["draft"].get("text")
    return json.dumps(card["check_result"]["issues"], ensure_ascii=False)


def asked(engine, supervisor):
    with engine.begin() as conn:
        rid = start(conn, body=QUESTION)
    run_all(engine, rid, supervisor)
    return last_issues(engine, rid)


def test_ai_down_says_the_ai_stopped_not_sensitive(seeded_db):
    issues = asked(seeded_db, Reader(DOWN))
    assert "AI가 잠시 멈춰" in issues and "직접 써 주세요" in issues and "민감" not in issues


def test_ai_said_sensitive_still_says_sensitive(seeded_db):
    issues = asked(seeded_db, sensitive(QUESTION))
    assert "민감한 정보일 수 있어" in issues and "멈춰" not in issues


def test_follow_up_while_ai_is_down_uses_the_latest_classification(seeded_db):
    """앞 글은 AI가 민감하다고 분류했고, 이어 쓴 글에서 AI가 멈췄다."""
    with seeded_db.begin() as conn:
        rid = start(conn, body=QUESTION)
    run_all(seeded_db, rid, sensitive(QUESTION))
    card = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"][-1]
    decisions.decide(users.get_user(seed.TEACHER), card["id"], DecisionIn(
        version=card["version"], decision="edit_approve", edited_content=dict(text="[TEST] 9시까지 보내 주세요.")))
    with seeded_db.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, NEXT)
    run_all(seeded_db, rid, Reader(DOWN))
    issues = last_issues(seeded_db, rid)
    assert "AI가 잠시 멈춰" in issues and "민감" not in issues
