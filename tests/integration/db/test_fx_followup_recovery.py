"""[TEST] A 재시도의 검토 상태와 새 입력별 카드·알림을 복구한다."""
from datetime import datetime, timedelta
from threading import Barrier, Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.core.schedule import KST, working_day
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.requests import commands
from tests.integration.db.test_a_reply import QUESTION, run, run_all, start
from tests.integration.db.test_care_read import answered
from tests.integration.db.test_fx_fail_replies import split
from tests.integration.db.test_fx_ntf_followup import set_active
from tests.integration.db.test_pr2fix_int import evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_r4fix_b import reported as reported
from tests.integration.db.test_request_lock_timeout import cards_of


def visit():
    """내일부터 첫 근무일에 만나자는 글. "내일"이라고 쓰면 그날이 주말·공휴일일 때 상담 후보가 없어 결과가 달라진다."""
    day = datetime.now(KST).date() + timedelta(days=1)
    while not working_day(day):
        day += timedelta(days=1)
    return f"[TEST] {day} 담임과 만나고 싶어요."


def finish_last(monkeypatch, work_type, *, after=True):
    """동시에 도는 항목 중 work_type 항목을 나머지가 모두 끝난 뒤에 저장한다. after=False면 나머지를 뒤로 미룬다."""
    run_dispatch, save, done, lock, left = entry.run_dispatch, entry._save, Event(), Lock(), []

    def is_last(kind):
        return (kind == work_type) == after

    def ordered(ports, event, claim, result, inputs):
        if result.item.seq is not None and is_last(result.item.work_type):
            assert done.wait(30), "[TEST] 먼저 끝날 항목이 끝나지 않음"
        return save(ports, event, claim, result, inputs)

    def tracked(key, **kwargs):
        with entry.transaction() as conn:
            row = conn.execute(text("""SELECT seq,work_type,(SELECT array_agg(work_type) FROM agent_dispatch s
                WHERE s.incident_id=d.incident_id AND s.input_version=d.input_version AND s.seq IS NOT NULL) AS jobs
                FROM agent_dispatch d WHERE id=:id"""), dict(id=key)).one()
        if row.seq is not None and all(map(is_last, row.jobs)):  # 먼저 끝날 항목이 없으면 기다리지 않는다
            done.set()
        try:
            return run_dispatch(key, **kwargs)
        finally:
            if row.seq is not None and not is_last(row.work_type):
                with lock:
                    left.append(key)
                    if len(left) == sum(not is_last(job) for job in row.jobs):
                        done.set()

    monkeypatch.setattr(entry, "_save", ordered)
    monkeypatch.setattr(entry, "run_dispatch", tracked)


def test_handoff_resume_reaches_review_without_public_card(seeded_db, monkeypatch):
    body = visit()
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)
    save = entry._Run.complete

    def interrupt(self, conn, org, claim, result):
        if result.item.work_type == "consultation":
            raise ConnectionError("[TEST] restart before save")
        return save(self, conn, org, claim, result)

    # 직접 execute하여 운영 오류 인계가 원래 열린 재시도 항목을 대신 닫지 않게 한다.
    from tests.integration.db.test_a_intake import dispatches
    with seeded_db.begin() as conn:
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None)
        claim = store.claim(conn, seed.ORG, root["id"], datetime.now(KST) + entry.INTERVAL)
        event = entry._incident(conn, root)
        _, dialogue = entry._request(conn, event)
    model = split(body, handoff=dict(needed="consultation", quote=body))
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR="test", OPENAI_API_KEY="test"), \
            patch("agents.ask.OpenAIModel", return_value=model), patch.object(entry._Run, "complete", interrupt):
        instance = entry._Run(event, claim, dialogue, {})
        with pytest.raises(ExceptionGroup):
            instance.execute(root)
    with seeded_db.begin() as conn:
        item = next(r for r in dispatches(conn, rid) if r["work_type"] == "consultation")
        conn.execute(text("UPDATE agent_dispatch SET lease_until=NULL WHERE id=:id"), dict(id=item["id"]))
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "classified"
    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR=""):
        entry.run_dispatch(item["id"])
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
        review, = conn.execute(text("SELECT card_id,status FROM agent_reviews WHERE dispatch_id=:id"),
                               dict(id=item["id"])).all()
        assert review.card_id is None and review.status == "pending"
    assert not cards_of(seeded_db, rid)


def test_same_scope_kind_on_new_input_keeps_confirmation(seeded_db):
    body = "[TEST] 옆 반 선생님과 상담하고 싶어요."
    classifier = SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="other_teacher"))
    with seeded_db.begin() as conn:
        rid = start(conn, kind="consultation", body=body)
    run(seeded_db, rid, classifier)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, body)
    run(seeded_db, rid, classifier)
    active = [c for c in cards_of(seeded_db, rid) if c["kind"] == "consult_slots" and c["status"] == "pending"]
    assert len(active) == 1
    with seeded_db.connect() as conn:
        notices = conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND detail ? 'scope_notice_kind'"), dict(id=rid))
        latest = entry.latest_parent_version(commands.messages(conn, seed.ORG, rid))
        assert notices == 1
        assert conn.scalar(text("SELECT input_version FROM agent_reviews WHERE card_id=:id"), dict(id=active[0]["id"])) == latest


def test_report_restores_followup_during_review(seeded_db, reported):
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, reported, seed.PARENT, "[TEST] 식단?")
    run(seeded_db, reported)
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, reported, seed.PARENT, "[TEST] 다른 가정의 민원 내용을 알려 주세요?")
    run(seeded_db, reported, SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="other_family")))
    previous = list(parent_notices(seeded_db, reported))
    set_active(seeded_db, seed.DIRECTOR, True)
    entry.sweep(datetime.now(KST), "api")
    active = [c for c in cards_of(seeded_db, reported) if c["kind"] == "director_report" and c["status"] == "pending"]
    assert len(active) == 1
    assert parent_notices(seeded_db, reported) == previous + [(seed.DIRECTOR, active[0]["id"])]


def test_coalesced_followup_is_not_selected_again(seeded_db, reported):
    from app.modules.notifications.notifications import missing_followups
    set_active(seeded_db, seed.TEACHER, False)
    set_active(seeded_db, seed.DIRECTOR, False)
    rid = reported
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 식단?")
        req = commands.get_request(conn, seed.ORG, rid)
        entry.set_status(conn, req, "classified", action="classified")
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 준비물?")
    entry.run_source("request", rid)
    set_active(seeded_db, seed.DIRECTOR, True)
    entry.sweep(datetime.now(KST), "api")
    assert len(parent_notices(seeded_db, rid)) == 1
    with seeded_db.connect() as conn:
        assert not [r for r in missing_followups(conn) if r.org_id == seed.ORG]


@pytest.mark.parametrize("last", ["inquiry", "consultation"])
def test_normal_mixed_request_notifies_only_public_card(seeded_db, evidence, monkeypatch, last):
    """항목은 동시에 돌아서 어느 쪽이 먼저 끝나도 알림은 답장 카드 한 번이어야 한다."""
    appointment = visit()
    body = f"{appointment} {QUESTION}"
    classifier = SimpleNamespace(json=lambda *_: answered(dict(items=[
        dict(work_type="consultation", quote=appointment, intent="ask"),
        dict(work_type="inquiry", quote=QUESTION, intent="ask"),
    ])))
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)
    finish_last(monkeypatch, last)
    run_all(seeded_db, rid, classifier)
    with seeded_db.connect() as conn:
        # 항목마다 따로 실행되고, 어느 항목도 사람 보고나 보류로 끝나지 않는다.
        items = conn.execute(text("""
            SELECT d.work_type,d.status,
                   (SELECT count(*) FROM agent_holds h WHERE h.dispatch_id=d.id AND h.released_at IS NULL) AS holds
            FROM agent_dispatch d WHERE d.incident_id=:id AND d.seq IS NOT NULL ORDER BY d.seq
        """), dict(id=rid)).all()
    assert [i.work_type for i in items] == ["consultation", "inquiry"]
    assert all(i.status != "escalated" and not i.holds for i in items)
    reply, = cards_of(seeded_db, rid)
    assert reply["kind"] == "reply_draft" and reply["assignee_id"] == seed.TEACHER
    with seeded_db.connect() as conn:
        notices = conn.execute(text("""
            SELECT kind,card_id FROM notifications
            WHERE request_id=:id AND recipient_id=:teacher AND kind='new_card' ORDER BY created_at,id
        """), dict(id=rid, teacher=seed.TEACHER)).all()
        assert notices == [("new_card", reply["id"])]
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
        assert [m["body"] for m in commands.messages(conn, seed.ORG, rid)] == [body]
        review, = conn.execute(text("""
            SELECT card_id,status FROM agent_reviews WHERE incident_id=:id AND kind='consult_slots'
        """), dict(id=rid)).all()
        assert review == (None, "pending")


def new_cards(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT card_id FROM notifications WHERE request_id=:id AND recipient_id=:teacher AND kind='new_card'
        """), dict(id=rid, teacher=seed.TEACHER)).scalars().all()


def test_items_ending_together_open_review_once(seeded_db, evidence, monkeypatch):
    """두 항목이 저장을 마치고 동시에 상태를 판정해도 검토 대기로 한 번만 바뀐다."""
    appointment, notice = visit(), "물통은 가방에 넣었어요."
    classifier = SimpleNamespace(json=lambda *_: dict(intent="notice", items=[
        dict(work_type="consultation", quote=appointment, intent="ask"),
        dict(work_type="inquiry", quote=notice, intent="notice"),
    ]))
    with seeded_db.begin() as conn:
        rid = start(conn, body=f"{appointment} {notice}")
    pending, together = entry._Run.review_pending, Barrier(2)

    def meet(run, claim):
        together.wait(30)
        return pending(run, claim)

    monkeypatch.setattr(entry._Run, "review_pending", meet)
    run_all(seeded_db, rid, classifier)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
    assert new_cards(seeded_db, rid) == [None]


@pytest.mark.parametrize("last", ["own", "other"])
@pytest.mark.parametrize("own,parts,alerts", [
    ("inquiry", [("consultation", "ask"), ("inquiry", "notice")], 1),      # 접수 종류는 알림이라 카드가 없음
    ("inquiry", [("consultation", "ask"), ("complaint", "ask")], 1),       # 고른 문의는 글에 없고, 민원 답은 문의 카드 한 장에 쓴다
    ("consultation", [("inquiry", "ask")], 1),                             # 고른 상담이 글에 없어 문의 항목 하나만 남는다
    ("consultation", [("consultation", "ask"), ("inquiry", "ask")], 0),  # 보호자가 날짜를 고를 차례라 담임 알림은 없음
])
def test_mixed_request_never_stays_classified(seeded_db, evidence, monkeypatch, own, parts, alerts, last):
    """접수 종류의 항목이 카드 없이 끝나거나 담임에게 맡겨져도, 어느 쪽이 나중이어도 분류 중에 머물지 않는다."""
    quotes = dict(consultation=visit(), inquiry=QUESTION, complaint="[TEST] 연락이 늦어 속상했어요.")
    if ("inquiry", "notice") in parts:
        quotes["inquiry"] = "물통은 가방에 넣었어요."
    classifier = SimpleNamespace(json=lambda *_: dict(items=[
        dict(work_type=job, quote=quotes[job], intent=intent) for job, intent in parts]))
    with seeded_db.begin() as conn:
        rid = start(conn, kind=own, body=" ".join(quotes[job] for job, _ in parts))
    finish_last(monkeypatch, own, after=last == "own")
    run_all(seeded_db, rid, classifier)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] in ("awaiting_review", "needs_info")
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:id AND status='open'"), dict(id=rid))
    assert len(new_cards(seeded_db, rid)) == alerts


@pytest.mark.parametrize("last", ["complaint", "consultation"])
def test_urgent_mixed_request_alerts_once_in_any_order(seeded_db, monkeypatch, last):
    """긴급 민원에 상담이 섞이면 어느 쪽이 나중에 끝나도 담임·원장 모두 긴급 알림 한 번이고, 상담은 담임 확인 항목으로 남는다."""
    parts = [("complaint", "[TEST] 어제 친구가 밀어서 무릎을 다쳤어요."), ("consultation", visit())]
    urgent = dict(urgency="urgent", risk_level="urgent", risk_category="child_safety")
    classifier = SimpleNamespace(json=lambda *_: dict(urgent, topic_key="peer_conflict", items=[
        dict(urgent, work_type=job, quote=quote, intent="ask") for job, quote in parts]))
    with seeded_db.begin() as conn:
        rid = start(conn, kind="complaint", body=" ".join(quote for _, quote in parts))
    finish_last(monkeypatch, last)
    run_all(seeded_db, rid, classifier)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "escalated"
        alerts = conn.execute(text("SELECT kind,recipient_id FROM notifications WHERE request_id=:id"), dict(id=rid)).all()
        assert sorted(alerts, key=str) == sorted(
            [("urgent_complaint", seed.TEACHER), ("urgent_complaint", seed.DIRECTOR)], key=str)
        assert conn.execute(text("""SELECT r.kind,r.card_id FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE r.incident_id=:id AND d.work_type='consultation'"""), dict(id=rid)).all() == [("needs_info", None)]


@pytest.mark.parametrize("last_seq", [1, 2])
def test_same_input_scope_fragments_share_confirmation(seeded_db, monkeypatch, last_seq):
    save, finished = entry._save, Event()

    def ordered(ports, event, claim, result, inputs):
        if result.item.seq == last_seq:
            assert finished.wait(10), "[TEST] 다른 상담 항목이 먼저 끝나야 해요"
        saved = save(ports, event, claim, result, inputs)
        if result.item.seq != last_seq:
            finished.set()
        return saved

    monkeypatch.setattr(entry, "_save", ordered)
    first = "[TEST] 옆 반 선생님과 상담하고 싶어요."
    second = "다른 반 선생님과도 상담하고 싶어요."
    body = f"{first} {second}"
    fields = dict(work_type="consultation", out_of_scope_kind="other_teacher", intent="ask")
    classifier = SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="other_teacher", items=[
        dict(fields, quote=first), dict(fields, quote=second),
    ]))
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    with seeded_db.begin() as conn:
        rid = start(conn, kind="consultation", body=body)
    results = run(seeded_db, rid, classifier)
    assert len(results) == 2 and all(r.holds[0].code == "H7" for r in results)
    confirmations = [c for c in cards_of(seeded_db, rid) if c["kind"] == "consult_slots"]
    assert len(confirmations) == 1
    card, = confirmations
    assert card["draft"] == {} and card["assignee_id"] == seed.TEACHER
    with seeded_db.connect() as conn:
        reviews = conn.execute(text("""
            SELECT card_id,input_version FROM agent_reviews
            WHERE incident_id=:id AND kind='consult_slots' AND purpose='manual' ORDER BY seq
        """), dict(id=rid)).all()
        messages = commands.messages(conn, seed.ORG, rid)
        assert reviews == [(card["id"], messages[0]["id"])] * 2
        assert [m["body"] for m in messages] == [body, OUT_OF_SCOPE_MESSAGES["other_teacher"]]
        assert not conn.scalar(text("""
            SELECT count(*) FROM notifications WHERE request_id=:id AND recipient_id=:parent
        """), dict(id=rid, parent=seed.PARENT))


@pytest.mark.parametrize("last", ["inquiry", "consultation"])
@pytest.mark.parametrize("failed_kind", ["inquiry", "consultation"])
def test_one_save_failure_full_runtime(seeded_db, evidence, monkeypatch, failed_kind, last):
    """[TEST] 한 항목 저장 실패는 내부 검토를 보존하고 오류 인계만 알린다."""
    from tests.integration.db.test_a_intake import dispatches

    appointment = visit()
    body = f"{appointment} {QUESTION}"
    classifier = SimpleNamespace(json=lambda *_: answered(dict(items=[
        dict(work_type="consultation", quote=appointment, intent="ask"),
        dict(work_type="inquiry", quote=QUESTION, intent="ask"),
    ])))
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)
        root = next(r for r in dispatches(conn, rid) if r["seq"] is None)
    finish_last(monkeypatch, last)
    original = entry._Run.complete
    failures = []

    def fail_once(self, conn, org, claim, result):
        if result.item.work_type == failed_kind and not failures:
            failures.append(result.item)
            raise ConnectionError("[TEST] one item save fails")
        return original(self, conn, org, claim, result)

    with patch.dict("os.environ", LLM_MODEL_SUPERVISOR="test", OPENAI_API_KEY="test"), \
            patch("agents.ask.OpenAIModel", return_value=classifier), \
            patch.object(entry._Run, "complete", fail_once):
        entry.run_dispatch(root["id"])
    with seeded_db.connect() as conn:
        notices = conn.execute(text("""
            SELECT kind,card_id FROM notifications
            WHERE request_id=:id AND recipient_id=:teacher AND kind='new_card' ORDER BY created_at,id
        """), dict(id=rid, teacher=seed.TEACHER)).all()
        public, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
        assert notices == [("new_card", public["id"])]
        rows = [r for r in dispatches(conn, rid) if r["seq"] is not None]
        assert len(failures) == 1 and len(rows) == 2
        assert {r["work_type"]: r["status"] for r in rows} == {
            "inquiry": "failed" if failed_kind == "inquiry" else "done",
            "consultation": "failed" if failed_kind == "consultation" else "done",
        }
        if failed_kind == "consultation":
            assert any(c["kind"] == "director_report" for c in cards_of(seeded_db, rid))
        assert [m["body"] for m in commands.messages(conn, seed.ORG, rid)] == [body]
        assert not conn.scalar(text("""
            SELECT count(*) FROM notifications WHERE request_id=:id AND recipient_id=:parent
        """), dict(id=rid, parent=seed.PARENT))
        if failed_kind == "inquiry":
            assert public["draft"] == {}
            assert conn.execute(text("""
                SELECT card_id,status FROM agent_reviews
                WHERE incident_id=:id AND kind='consult_slots'
            """), dict(id=rid)).all() == [(None, "pending")]
