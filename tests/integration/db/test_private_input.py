"""[TEST] 기억 추출·거절 규칙이 바깥 AI로 보내는 글에 민감한 말과 다른 아이 이름이 없는지 봐요."""
import json

from sqlalchemy import text

from app.core.db import transaction
from tests.integration.api.test_memory_parent import CARE
from tests.integration.db.test_answer_t33 import create_card
from tests.integration.db.test_memories import fake_memory_model, reject_with
from tests.integration.db.test_memory_learning import approve


def test_private_words_in_parent_body_are_masked_before_the_memory_model(db_client, monkeypatch):
    """진단·가정사 표현은 가린 채로만 기억 AI에 가요. 같은 글의 다른 부탁은 볼 수 있고, AI가 고르지 않으면 저장도 없어요."""
    calls = fake_memory_model(monkeypatch, {"candidates": []})
    card, _, _ = create_card(db_client, "[TEST] 아이가 천식 진단을 받았어요. " + CARE["content"])
    approve(db_client, card, "approve")
    assert [call["parent_body"] for call in calls] == ["[TEST] 아이가 [비공개] [비공개]을 받았어요. " + CARE["content"]]
    with transaction() as c:
        assert c.scalar(text("SELECT count(*) FROM memories")) == 0
        assert c.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'")) == 0
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요. " + CARE["content"])
    approve(db_client, card, "approve")
    assert len(calls) == 2 and not any(word in json.dumps(calls, ensure_ascii=False) for word in ("천식", "진단"))


def test_rejection_text_masks_every_child_of_the_org_before_the_rule_model(db_client, seeded_db, monkeypatch):
    """거절 글 속 다른 반 아이 이름도 저장·규칙 AI 입력에서 가려요(반 하나만 가리던 것을 원 전체로)."""
    other_class = "바다"  # 햇님반 아이. 거절하는 담임·요청은 별빛반이에요.
    seen = fake_memory_model(monkeypatch, {"rule": None})
    for _ in range(3):
        reject_with(db_client, "slot_unavailable", f"[TEST] {other_class}랑 같은 시간은 어려워요")
    assert len(seen) == 1 and other_class not in json.dumps(seen, ensure_ascii=False)
    with seeded_db.connect() as connection:
        saved = connection.scalars(text("SELECT content FROM memories WHERE kind='rejection_reason'")).all()
    assert len(saved) == 3 and all(other_class not in value and "○○" in value for value in saved)
