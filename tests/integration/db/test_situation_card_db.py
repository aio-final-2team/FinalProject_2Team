"""요청 당시 반을 기준으로 상황 카드를 만들고 기관 경계를 지켜요."""

from datetime import date, datetime

from sqlalchemy import text

from agents.graphs.answer import _common, day_label
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents.answer import request_who


def test_request_card_uses_requested_classroom_after_child_moves(seeded_db):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE org_id=:org AND id=:child"),
                     {"room": seed.CLASS_SUN, "org": seed.ORG, "child": seed.CHILD})
    req = {"org_id": seed.ORG, "child_id": seed.CHILD, "classroom_id": seed.CLASS_STAR}

    who = request_who(req)
    prompt = _common(date(2026, 12, 22), who)

    assert who["child"] == "하늘"
    assert who["classroom"] == "만 4세 별빛반" and who["age_group"] == 4
    assert who["today"] == datetime.now(KST).date()
    assert f"- 오늘: {day_label(who['today'])}" in prompt
    assert str(seed.ORG) not in prompt and str(seed.CLASS_STAR) not in prompt and str(seed.CHILD) not in prompt


def test_request_card_does_not_read_classroom_from_another_organization(seeded_db):
    req = {"org_id": seed.ORG, "child_id": seed.CHILD, "classroom_id": seed.NEIGHBORHOOD_CLASS}

    who = request_who(req)
    prompt = _common(date(2026, 12, 22), who)

    assert who["classroom"] is None and who["age_group"] is None
    assert "- 이 아이의 반: 모름" in prompt and "- 이 아이의 나이: 모름" in prompt
    assert str(seed.NEIGHBORHOOD_CLASS) not in prompt and str(seed.ORG) not in prompt
