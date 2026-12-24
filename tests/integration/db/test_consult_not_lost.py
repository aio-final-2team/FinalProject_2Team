"""[TEST] AI가 한 항목만 낸 문의에서도 분명한 상담 부탁을 배정한다."""

from app.modules.cards import commands as cards
from app.modules.orchestration import entry
from app.modules.orchestration.interfaces import RoleResult
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import ORG, run_all, start


BODY = "어제 친구가 밀어서 무릎을 다쳤는데 연락이 없어서 속상했어요. 상담도 하고 싶어요"


class OneInquiryItem:
    def json(self, system, user):
        return {"topic_key": "peer_conflict", "urgency": "urgent", "risk_level": "urgent",
                "risk_category": "child_safety", "intent": "ask", "items": [
                    {"work_type": "inquiry", "quote": BODY, "urgency": "urgent",
                     "risk_level": "urgent", "risk_category": "child_safety"},
                ]}


def test_one_ai_item_keeps_urgent_report_and_restores_teacher_consultation(seeded_db, monkeypatch):
    monkeypatch.setattr(entry, "run_worker", lambda ports, event, items, *_args: [
        RoleResult(item, needs_info=("상담 요청을 확인해 주세요.",)) for item, _, _ in items
    ])
    with seeded_db.begin() as conn:
        rid = start(conn, body=BODY)
        root_id = next(row["id"] for row in dispatches(conn, rid) if row["seq"] is None)

    run_all(seeded_db, rid, OneInquiryItem())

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


def test_ordinary_inquiry_with_consultation_also_creates_one_teacher_task(seeded_db, monkeypatch):
    body = "다음 주 일정이 궁금해요. 상담도 하고 싶어요"

    class OrdinaryOneItem:
        def json(self, system, user):
            return {"topic_key": "other", "urgency": "normal", "intent": "ask", "items": [
                {"work_type": "inquiry", "quote": body},
            ]}

    def worker(ports, event, items, *_args):
        return [RoleResult(item, needs_info=("상담 요청을 확인해 주세요.",)) if item.work_type == "consultation"
                else RoleResult(item) for item, _, _ in items]

    monkeypatch.setattr(entry, "run_worker", worker)
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)

    run_all(seeded_db, rid, OrdinaryOneItem())

    with seeded_db.connect() as conn:
        rows = sorted((row for row in dispatches(conn, rid) if row["seq"] is not None), key=lambda row: row["seq"])
        assert [row["work_type"] for row in rows] == ["inquiry", "consultation"]
        consult = next(row for row in rows if row["work_type"] == "consultation")
        assert sum(review["kind"] == "needs_info" for review in cards.reviews(conn, ORG, consult["id"])) == 1
