"""[TEST] 다시 보내도 끝내지 못해 사람에게 넘길 때, 문의와 상담은 담임에게 카드 한 장과 알림 한 번으로 간다."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import WorkItem
from app.modules.requests import commands, runner, supervisor
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import QUESTION, start
from tests.integration.db.test_pr2fix_int import evidence as evidence
from tests.integration.db.test_request_lock_timeout import handoff_reasons

VISIT = ("consultation", "[TEST] 내일 담임과 만나고 싶어요.")
ASK = ("inquiry", QUESTION)
COMPLAINT = ("complaint", "[TEST] 안내가 늦어서 속상했어요.")
ASK_MORE = ("inquiry", "[TEST] 준비물은 무엇인가요?")


def registered(engine, kind, *parts, **flags):
    """접수와 분류는 끝났고 항목 실행만 남은 글을 만든다. 항목 번호 순서로 배정 ID를 돌려준다."""
    items, at = [], 0
    for seq, (job, quote) in enumerate(parts, 1):
        items.append(WorkItem(seq, job, (at, at + len(quote))))
        at += len(quote) + 1
    with engine.begin() as conn:
        rid = start(conn, kind=kind, body=" ".join(quote for _, quote in parts))
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None)
        claim = store.claim(conn, seed.ORG, root["id"], datetime.now(KST) + entry.INTERVAL)
        event = entry._incident(conn, root)
        fields, _ = supervisor.classify_items(kind, entry._request(conn, event)[1], None)
        supervisor.record_classification(conn, commands, event, dict(fields, **flags))
        return rid, store.register_items(conn, seed.ORG, claim, tuple(items))


def give_up(*keys):
    for key in keys:
        entry.run_dispatch(key, handoff=True)


def give_up_repeatedly(engine, rid, key):
    """재전송과 순회가 겹쳐 동시에, 그리고 뒤에 또 넘긴다."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(give_up, [key, key]))
    give_up(key)
    with engine.connect() as conn:
        assert next(r for r in dispatches(conn, rid) if r["id"] == key)["status"] == "done"


def staff_alerts(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT kind,recipient_id,body FROM notifications WHERE request_id=:id AND recipient_id<>:parent
            ORDER BY created_at,id
        """), dict(id=rid, parent=seed.PARENT)).all()


def outcome(engine, rid):
    with engine.connect() as conn:
        cards = conn.execute(text("SELECT id,kind,assignee_id,draft,check_result FROM cards WHERE request_id=:id"),
                             dict(id=rid)).all()
        alerts = conn.execute(text("SELECT kind,recipient_id FROM notifications WHERE request_id=:id"), dict(id=rid)).all()
        assert not [r for r in dispatches(conn, rid) if r["status"] == "open"]
        return cards, alerts, commands.get_request(conn, seed.ORG, rid)["status"]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_two_questions_share_one_card(seeded_db, db_client, order):
    rid, keys = registered(seeded_db, "inquiry", ASK, ASK_MORE)
    give_up(*(keys[i] for i in order))
    (card,), alerts, status = outcome(seeded_db, rid)
    assert (card.kind, card.assignee_id) == ("reply_draft", seed.TEACHER)
    assert card.check_result["issues"][0]["problem"] == runner.HANDOFF_FACTS["card_missing"]
    assert (alerts, status) == ([("new_card", seed.TEACHER)], "awaiting_review")
    assert handoff_reasons(seeded_db, rid) == ["card_missing"] * 2
    # 담임이 카드에서 한 번 답하면 두 문의의 검토가 함께 끝난다.
    sent = decide(db_client, card.id, "edit_approve", edited_content={"text": "[TEST] 두 가지 모두 안내드려요."})
    assert sent.status_code == 200, sent.text
    with seeded_db.connect() as conn:
        reviews = conn.execute(text("SELECT card_id,status FROM agent_reviews WHERE incident_id=:id"), dict(id=rid)).all()
    assert len(reviews) == 2 and {r.card_id for r in reviews} == {card.id}
    assert not {r.status for r in reviews} & {"pending", "unassigned"}


def test_question_joins_card_left_by_ai_failure(seeded_db):
    rid, keys = registered(seeded_db, "inquiry", ASK, ASK_MORE)
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""), \
            patch.object(entry, "run_worker", side_effect=RuntimeError("[TEST] 장애")):
        entry.run_dispatch(keys[0])
    give_up(keys[1])
    cards, alerts, _ = outcome(seeded_db, rid)
    assert [c.kind for c in cards] == ["reply_draft"] and alerts == [("new_card", seed.TEACHER)]
    assert handoff_reasons(seeded_db, rid) == ["ai_failed", "card_missing"]


def test_finished_answer_keeps_its_own_card(seeded_db, evidence):
    """먼저 끝난 답에는 끊긴 문의를 얹지 않는다. 담임이 답할 빈 카드가 따로 있어야 한다."""
    rid, keys = registered(seeded_db, "inquiry", ASK, ASK_MORE)
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        entry.run_dispatch(keys[0])
    give_up(keys[1])
    cards, _, _ = outcome(seeded_db, rid)
    assert sorted(bool(c.draft.get("text")) for c in cards) == [False, True]


def test_consultation_goes_to_teacher(seeded_db):
    rid, keys = registered(seeded_db, "consultation", VISIT)
    give_up(*keys)
    (card,), alerts, status = outcome(seeded_db, rid)
    assert (card.kind, card.assignee_id) == ("reply_draft", seed.TEACHER)
    assert not card.draft.get("text")
    assert (alerts, status) == ([("new_card", seed.TEACHER)], "awaiting_review")


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_question_and_consultation_alert_teacher_once(seeded_db, order):
    rid, keys = registered(seeded_db, "inquiry", VISIT, ASK)
    give_up(*(keys[i] for i in order))
    give_up(*keys)
    cards, alerts, status = outcome(seeded_db, rid)
    assert [(c.kind, c.assignee_id) for c in cards] == [("reply_draft", seed.TEACHER)]
    assert (alerts, status) == ([("new_card", seed.TEACHER)], "awaiting_review")
    with seeded_db.connect() as conn:
        # 상담은 담임 검토함의 확인 항목으로 남는다.
        assert conn.execute(text("""
            SELECT r.kind,r.assignee_id,r.status FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE r.incident_id=:id AND d.work_type='consultation'
        """), dict(id=rid)).all() == [("needs_info", seed.TEACHER, "pending")]


@pytest.mark.parametrize("answered", [False, True], ids=["waiting", "sent"])
def test_consultation_cut_after_answer_alerts_teacher_once(seeded_db, db_client, evidence, answered):
    """답장이 먼저 끝나고 상담만 끊기면 검토함에만 남으므로 담임에게 따로 한 번 알린다. 원장에게는 가지 않는다."""
    rid, (visit, ask) = registered(seeded_db, "inquiry", VISIT, ASK)
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        entry.run_dispatch(ask)
    if answered:
        with seeded_db.connect() as conn:
            card = conn.scalar(text("SELECT id FROM cards WHERE request_id=:id"), dict(id=rid))
        assert decide(db_client, card).status_code == 200

    first = ("new_card", seed.TEACHER, None)
    assert staff_alerts(seeded_db, rid) == [first]
    give_up_repeatedly(seeded_db, rid, visit)
    assert staff_alerts(seeded_db, rid) == [first, ("new_card", seed.TEACHER, "상담 요청을 검토함에서 확인해 주세요.")]


@pytest.mark.parametrize("cut,name", [(ASK, "문의를"), (COMPLAINT, "민원을")], ids=["inquiry", "complaint"])
def test_question_cut_after_consultation_alerts_teacher_once(seeded_db, evidence, cut, name):
    """상담으로 접수한 글에서 상담은 끝나고 섞인 문의나 민원만 끊겨도 담임에게 한 번 알린다."""
    rid, (visit, other) = registered(seeded_db, "consultation", VISIT, cut)
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        entry.run_dispatch(visit)
    before = staff_alerts(seeded_db, rid)
    give_up_repeatedly(seeded_db, rid, other)
    assert staff_alerts(seeded_db, rid) == [*before, ("new_card", seed.TEACHER, f"{name} 검토함에서 확인해 주세요.")]
    assert seed.DIRECTOR not in {a.recipient_id for a in staff_alerts(seeded_db, rid)}


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_consultation_and_question_alert_teacher_once(seeded_db, order):
    """상담으로 접수한 글에서 상담과 문의가 함께 끊기면 상담 카드 알림 하나로 알린다."""
    rid, keys = registered(seeded_db, "consultation", VISIT, ASK)
    give_up(*(keys[i] for i in order))
    give_up(*keys)
    cards, alerts, _ = outcome(seeded_db, rid)
    assert [(c.kind, c.assignee_id) for c in cards] == [("reply_draft", seed.TEACHER)]
    assert alerts == [("new_card", seed.TEACHER)]


def test_uncertain_consultation_still_reaches_director(seeded_db):
    rid, keys = registered(seeded_db, "consultation", VISIT, risk_level="uncertain")
    give_up(*keys)
    cards, alerts, status = outcome(seeded_db, rid)
    assert [(c.kind, c.assignee_id) for c in cards] == [("director_report", seed.DIRECTOR)]
    assert seed.DIRECTOR in {a.recipient_id for a in alerts} and status == "escalated"
