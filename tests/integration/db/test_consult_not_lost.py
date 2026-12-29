"""[TEST] AI가 문의에서 나눈 상담 부탁은 긴급한 글에서도 담임에게 한 건 남고, AI가 나누지 않은 글은 코드가 쪼개지 않는다."""

import pytest

from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import entry
from app.modules.orchestration.interfaces import RoleResult
from app.modules.requests import commands
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import ORG, run_all, start


HURT, ASK = "어제 친구가 밀어서 무릎을 다쳤는데 연락이 없어서 속상했어요.", "상담도 하고 싶어요"
BODY = f"{HURT} {ASK}"


class UrgentWithConsultation:
    def json(self, system, user):
        return {"topic_key": "peer_conflict", "urgency": "urgent", "risk_level": "urgent",
                "risk_category": "child_safety", "intent": "ask", "items": [
                    {"work_type": "inquiry", "quote": HURT, "urgency": "urgent",
                     "risk_level": "urgent", "risk_category": "child_safety"},
                    {"work_type": "consultation", "quote": ASK},
                ]}


def test_urgent_report_and_teacher_consultation_both_remain(seeded_db, monkeypatch):
    monkeypatch.setattr(entry, "run_worker", lambda ports, event, items, *_args: [
        RoleResult(item, needs_info=("상담 요청을 확인해 주세요.",)) for item, _, _ in items
    ])
    with seeded_db.begin() as conn:
        rid = start(conn, body=BODY)
        root_id = next(row["id"] for row in dispatches(conn, rid) if row["seq"] is None)

    run_all(seeded_db, rid, UrgentWithConsultation())

    with seeded_db.connect() as conn:
        rows = sorted((row for row in dispatches(conn, rid) if row["seq"] is not None), key=lambda row: row["seq"])
        assert [row["work_type"] for row in rows] == ["inquiry", "consultation"]
        assert len([review for row in rows for review in cards.reviews(conn, ORG, row["id"])
                    if review["kind"] == "director_report" and review["purpose"] == "human"]) == 1
        consult_reviews = [review for row in rows if row["work_type"] == "consultation"
                           for review in cards.reviews(conn, ORG, row["id"])]
        assert any(review["kind"] == "needs_info" and review["status"] == "pending" for review in consult_reviews)

    entry.run_dispatch(root_id)

    with seeded_db.connect() as conn:
        rows = sorted((row for row in dispatches(conn, rid) if row["seq"] is not None), key=lambda row: row["seq"])
        assert [row["work_type"] for row in rows] == ["inquiry", "consultation"]
        assert sum(review["kind"] == "needs_info" for row in rows for review in cards.reviews(conn, ORG, row["id"])) == 1


@pytest.mark.parametrize("parts", [
    [("inquiry", "다음 주 일정이 궁금해요."), ("consultation", "상담도 하고 싶어요")],
    [("inquiry", "준비물 알려 주세요."), ("inquiry", "언어 상담 센터 추천 부탁드려요")],
    [("inquiry", "낮잠 시간이 궁금해요."), ("inquiry", "직접 만든 이야기책을 아이들에게 읽어 주고 싶어요")],
])
def test_only_the_consultation_the_ai_found_becomes_a_teacher_task(seeded_db, monkeypatch, parts):
    body, jobs = " ".join(quote for _, quote in parts), [job for job, _ in parts]

    class Items:
        def json(self, system, user):
            return {"topic_key": "other", "urgency": "normal", "intent": "ask", "items": [
                {"work_type": job, "quote": quote} for job, quote in parts
            ]}

    def worker(ports, event, items, *_args):
        return [RoleResult(item, needs_info=("상담 요청을 확인해 주세요.",)) if item.work_type == "consultation"
                else RoleResult(item) for item, _, _ in items]

    monkeypatch.setattr(entry, "run_worker", worker)
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)

    run_all(seeded_db, rid, Items())

    with seeded_db.connect() as conn:
        rows = sorted((row for row in dispatches(conn, rid) if row["seq"] is not None), key=lambda row: row["seq"])
        assert [row["work_type"] for row in rows] == jobs
        asked = [review for row in rows if row["work_type"] == "consultation" for review in cards.reviews(conn, ORG, row["id"])]
        assert [review["kind"] for review in asked] == ["needs_info"] * jobs.count("consultation")


@pytest.mark.parametrize("kind", ["inquiry", "consultation"])
def test_two_consultations_in_one_message_both_reach_the_teacher(seeded_db, kind):
    """때를 말하지 않고 따로 부탁한 상담 둘은 하나로 합치지 않아요. 담임에게 부탁이 하나씩 남아요."""
    parts = ["낮잠 문제로 선생님이랑 상담하고 싶어요.", "애 아빠도 따로 통화 상담 원해요."]

    class Two:
        def json(self, system, user):
            return {"topic_key": "other", "urgency": "normal", "intent": "ask", "items": [
                {"work_type": "consultation", "quote": quote, "slot_quote": None} for quote in parts
            ]}

    with seeded_db.begin() as conn:
        rid = start(conn, kind, " ".join(parts))
    run_all(seeded_db, rid, Two())
    with seeded_db.begin() as conn:
        rows = sorted((row for row in dispatches(conn, rid) if row["seq"] is not None), key=lambda row: row["seq"])
        reviews = [review for row in rows for review in cards.reviews(conn, ORG, row["id"])]
        assert [(review["kind"], review["status"]) for review in reviews] == [("consult_slots", "pending")] * 2
        # 상담으로 접수한 글이면 첫 상담은 바로 시간을 고른다. 나머지는 담임이 부탁마다 상담 요청을 하나씩 만든다.
        assert [bool(review["card_id"]) for review in reviews] == [kind == "consultation", False]
        left = rows[1:] if kind == "consultation" else rows
        made = [commands.create_followup(conn, ORG, row["id"], seed.TEACHER) for row in left]
        assert [commands.messages(conn, ORG, key)[0]["body"] for key in made] == parts[-len(left):]
