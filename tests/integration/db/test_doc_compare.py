"""[TEST] 새 자료를 쓰고 있는 자료와 맞춰 보고, 엇갈린 줄에서 사람이 맞는 쪽을 고른다."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from uuid import UUID

import pytest
from sqlalchemy import text

from agents import doc_compare
from app.core import db, jobs, users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.maintenance.doc_compare import backfill
from app.mock import seed
from app.modules.documents import answer, compare_check, compare_jobs, menu_check
from app.modules.orchestration import entry
from tests.integration.db.test_pr2fix_int import design_a as design_a

BASE = "/api/v1"
OLD, NEW = "재롱잔치는 12월 18일에 해요.", "재롱잔치는 12월 17일에 해요."


def headers(key):
    return {"Authorization": "Bearer " + issue_token(users.get_user(key))}


def upload(client, content, key=seed.DIRECTOR, rooms=(), **options):
    response = client.post(BASE + "/documents", headers=headers(key),
                           files={"file": ("[TEST] 소식.txt", content.encode(), "text/plain")},
                           data={"visibility": "all", "doc_type": "notice", "effective_from": "2026-12-01",
                                 "display_title": content[:20], "classroom_ids": [str(r) for r in rooms], **options})
    assert response.status_code == 202, response.text
    return response.json()["document"]["id"]


def show(client, doc, key=seed.DIRECTOR):
    response = client.get(f"{BASE}/documents/{doc}", headers=headers(key))
    assert response.status_code == 200, response.text
    return response.json()["document"]


def choose(client, doc, check, choice, key=seed.DIRECTOR):
    return client.post(f"{BASE}/documents/{doc}/conflicts/{check}", headers=headers(key), json={"choice": choice})


def tasks(client):
    return client.get(BASE + "/overview", headers=headers(seed.DIRECTOR)).json()["document_tasks"]


def alerts(engine):
    with engine.connect() as conn:
        return conn.scalars(text("SELECT recipient_id FROM notifications WHERE dedupe_key LIKE 'doc_compare:%'")).all()


@pytest.fixture
def reader(db_client, monkeypatch):
    """AI 대역. 같은 낱말로 시작하는 줄에 다른 날짜가 있으면 엇갈렸다고 답한다."""
    calls = []

    def compare(data, *, model=None, problems=()):
        assert not db.holding()
        calls.append(data)
        found = []
        for n, line in data["new"]["lines"][1:]:
            if day := re.search(r"12월 \d+일", line):
                old = [dict(line=k, value=other[0]) for doc in data["others"] for k, text_ in doc["lines"][1:]
                       if text_.split("는")[0] == line.split("는")[0] and (other := re.search(r"12월 \d+일", text_))
                       and other[0] != day[0]]
                if old:
                    found.append(doc_compare.Difference(what=line.split("는")[0], new=[dict(line=n, value=day[0])], old=old,
                                                        closed="방학" in line))
        return found, []

    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(menu_check, "extract", lambda **data: [menu_check.marker("empty")])
    monkeypatch.setattr(doc_compare, "compare", compare)
    return calls


def test_only_the_line_waits_and_the_director_chooses(db_client, seeded_db, reader):
    first = upload(db_client, OLD)
    with seeded_db.begin() as conn:  # 이 자료로 만들어 둔 답
        answer_id = conn.scalar(text("""
            INSERT INTO saved_answers(org_id,question,question_embedding,embedding_model,answer,approved_by)
            VALUES (:org,'재롱잔치 언제예요?',array_fill(0,ARRAY[1024])::vector,'[TEST]','12월 18일이에요',:user) RETURNING id
        """), dict(org=seed.ORG, user=seed.TEACHER))
        conn.execute(text("INSERT INTO saved_answer_sources(saved_answer_id,org_id,document_id) VALUES (:id,:org,:doc)"),
                     dict(id=answer_id, org=seed.ORG, doc=first))
    second = upload(db_client, NEW + "\n준비물은 실내화예요.")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM saved_answers WHERE id=:id"), dict(id=answer_id)) == "invalidated"
    found = show(db_client, second)
    assert found["status"] == "active" and found["comparison"] == "done" and found["open_conflicts"] == 1
    item, = found["conflicts"]
    assert (item["label"], item["kind"], item["side"], item["value"], item["other_value"]) == (
        "재롱잔치", "date", "new", "12월 17일", "12월 18일")
    assert item["other_document_id"] == first and item["can_choose"] and [x["quote"] for x in item["lines"]] == [NEW, OLD]
    assert show(db_client, first)["conflicts"][0]["side"] == "old"
    listed = db_client.get(BASE + "/documents", headers=headers(seed.DIRECTOR)).json()["items"]
    assert {d["id"]: d["open_conflicts"] for d in listed if d["open_conflicts"]} == {first: 1, second: 1}
    assert [(t["kind"], t["id"], t["what"]) for t in tasks(db_client)] == [("choose", second, "재롱잔치")]
    # 원 전체 자료는 담임이 볼 수는 있지만 고르지 못한다
    assert not show(db_client, second, seed.TEACHER)["conflicts"][0]["can_choose"]
    assert choose(db_client, second, item["id"], "new", seed.TEACHER).status_code == 403
    done = choose(db_client, first, item["id"], "new")
    assert done.status_code == 200 and done.json()["document"]["conflicts"][0]["choice"] == "new"
    assert choose(db_client, second, item["id"], "old").status_code == 409
    assert not tasks(db_client) and show(db_client, second)["open_conflicts"] == 0


def test_parent_sees_only_which_line_is_being_checked(db_client, reader):
    upload(db_client, OLD + "\n교사 회의는 비밀이에요.", visibility="staff")
    doc = upload(db_client, NEW)
    opened = db_client.get(f"{BASE}/documents/{doc}", headers=headers(seed.PARENT))
    body = opened.json()["document"]
    assert body["checking"] == [{"index": 0, "line": 1, "value": "12월 17일"}] and body["conflicts"] == []
    assert body["open_conflicts"] == 0 and body["comparison"] is None and "18일" not in opened.text
    choose(db_client, doc, show(db_client, doc)["conflicts"][0]["id"], "new")
    assert show(db_client, doc, seed.PARENT)["checking"] == []


@pytest.mark.parametrize("word,teacher_chooses", [("재롱잔치", True), ("겨울방학", False)])
def test_class_documents_belong_to_their_teacher_except_closed_days(db_client, seeded_db, reader, word, teacher_chooses):
    room = [seed.CLASS_STAR]
    upload(db_client, OLD.replace("재롱잔치", word), seed.TEACHER, room)
    doc = upload(db_client, NEW.replace("재롱잔치", word), seed.TEACHER, room)
    item, = show(db_client, doc, seed.TEACHER)["conflicts"]
    assert item["can_choose"] is teacher_chooses
    assert alerts(seeded_db) == ([seed.TEACHER] if teacher_chooses else [])
    assert len(tasks(db_client)) == (0 if teacher_chooses else 1)
    assert choose(db_client, doc, item["id"], "old", seed.TEACHER_OTHER).status_code == 404
    assert choose(db_client, doc, item["id"], "old", seed.TEACHER).status_code == (200 if teacher_chooses else 403)


def test_other_class_lines_never_reach_a_teacher_or_the_comparison(db_client, reader):
    star = upload(db_client, OLD, rooms=[seed.CLASS_STAR])
    sun = upload(db_client, NEW, rooms=[seed.CLASS_SUN])
    assert not show(db_client, sun)["conflicts"] and star not in str(reader)
    whole = upload(db_client, NEW.replace("17", "19"))
    assert {x["document_id"] for c in show(db_client, whole)["conflicts"] for x in c["lines"]} == {star, sun, whole}
    seen = show(db_client, whole, seed.TEACHER)
    assert {x["document_id"] for c in seen["conflicts"] for x in c["lines"]} == {star, whole} and "17일" not in str(seen)


def test_both_right_keeps_both_documents_and_is_not_asked_again(db_client, reader):
    first, second = upload(db_client, OLD), upload(db_client, NEW)
    choose(db_client, second, show(db_client, second)["conflicts"][0]["id"], "both")
    third = upload(db_client, OLD + "\n꽃다발은 받지 않아요.")
    assert [show(db_client, d)["status"] for d in (first, second, third)] == ["active"] * 3
    assert not tasks(db_client) and not show(db_client, third)["conflicts"]
    listed = {d["id"] for d in db_client.get(BASE + "/documents", headers=headers(seed.PARENT)).json()["items"]}
    assert {first, second, third} <= listed


def test_same_disagreement_is_one_question_until_the_losing_day_returns(db_client, seeded_db, reader):
    upload(db_client, OLD)
    second = upload(db_client, NEW)
    third = upload(db_client, OLD + "\n꽃다발은 받지 않아요.")
    item, = show(db_client, third)["conflicts"]
    assert len(item["lines"]) == 3 and item["side"] == "old" and len(tasks(db_client)) == 1
    assert choose(db_client, third, item["id"], "new").status_code == 200
    upload(db_client, NEW + "\n주차장은 비워 주세요.")  # 이긴 날을 다시 적은 자료는 묻지 않는다
    assert not tasks(db_client)
    again = upload(db_client, OLD + "\n점심은 원에서 먹어요.")  # 진 날이 또 올라오면 새로 묻는다
    assert [t["id"] for t in tasks(db_client)] == [again]
    assert {c["choice"] for c in show(db_client, second)["conflicts"]} == {"new", None}


def test_two_documents_uploaded_together_find_each_other_once(db_client, seeded_db, reader, monkeypatch):
    sent = []
    monkeypatch.setattr(jobs, "dispatch", lambda job, key, tasks: sent.append(key))
    first, second = upload(db_client, OLD), upload(db_client, NEW)

    def ready(status):
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE documents SET ingest_status=:s WHERE id=:id"), dict(s=status, id=first))

    def run(doc):
        entry.run_dispatch(compare_jobs.pending(seed.ORG, doc))

    ready("running")  # 먼저 올린 자료가 아직 저장 중일 때 나중 자료의 차례가 왔다
    run(second)
    assert not show(db_client, second)["conflicts"]
    ready("succeeded")
    run(first)
    item, = show(db_client, second)["conflicts"]
    assert item["side"] == "new"
    with seeded_db.connect() as conn:  # 나중 자료도 먼저 자료를 찾았을 때처럼 거꾸로 한 번 더 저장해도 한 줄이다
        data, back = (compare_jobs.materials(conn, seed.ORG, UUID(doc)) for doc in (first, second))
        job = conn.scalar(text("SELECT dispatch_id FROM event_checks"))
    found, _ = compare_check.extract(back["new"], [data["new"]])
    with seeded_db.begin() as conn:
        assert found and not compare_jobs.save(conn, seed.ORG, job, UUID(second), found)
        assert conn.scalar(text("SELECT count(*) FROM event_checks")) == 1


def test_only_one_of_two_choices_at_once_is_kept(db_client, reader):
    upload(db_client, OLD)
    doc = upload(db_client, NEW)
    check, gate = show(db_client, doc)["conflicts"][0]["id"], Barrier(2)

    def press(choice):
        gate.wait()
        return choose(db_client, doc, check, choice).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(press, ("new", "old"))) == [200, 409]


def test_failed_comparison_is_a_task_that_can_be_tried_again(db_client, reader, monkeypatch):
    upload(db_client, OLD)
    works = doc_compare.compare
    monkeypatch.setattr(doc_compare, "compare", lambda data, **_: (_ for _ in ()).throw(TimeoutError()))
    doc = upload(db_client, NEW)
    assert show(db_client, doc)["status"] == "active" and show(db_client, doc)["comparison"] == "failed"
    assert [(t["kind"], t["id"]) for t in tasks(db_client)] == [("retry", doc)]
    monkeypatch.setattr(doc_compare, "compare", works)
    url = f"{BASE}/documents/{doc}/comparison"
    assert db_client.post(url, headers=headers(seed.PARENT)).status_code == 403
    assert db_client.post(url, headers=headers(seed.DIRECTOR)).status_code == 202
    assert [(t["kind"], t["id"]) for t in tasks(db_client)] == [("choose", doc)]
    assert db_client.post(url, headers=headers(seed.DIRECTOR)).status_code == 409


def test_replacing_applies_at_once_and_closes_the_old_question(db_client, reader, monkeypatch):
    first, second = upload(db_client, OLD), upload(db_client, NEW)
    check = show(db_client, second)["conflicts"][0]["id"]
    fixed = upload(db_client, NEW + "\n날짜를 고쳐서 다시 보내요.", replaces_document_id=first)
    assert show(db_client, first)["status"] == "superseded" and show(db_client, fixed)["supersedes_id"] == first
    assert not tasks(db_client) and not show(db_client, second)["conflicts"]
    assert choose(db_client, second, check, "new").status_code == 409


def test_document_replaced_while_reading_leaves_nothing(db_client, seeded_db, reader, monkeypatch):
    first, works = upload(db_client, OLD), doc_compare.compare

    def slow(data, **_):
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE documents SET status='superseded' WHERE id=:id"), dict(id=first))
        return works(data)

    monkeypatch.setattr(doc_compare, "compare", slow)
    doc = upload(db_client, NEW)
    assert show(db_client, doc)["comparison"] == "done" and not show(db_client, doc)["conflicts"]


@pytest.mark.parametrize("first_checked", [True, False])
def test_document_checks_ask_each_difference_once(db_client, seeded_db, reader, design_a, monkeypatch, first_checked):
    """행사 이름이 달라도 AI가 낸 두 물음은 모두 보존하고, 두 번 순회해도 한 번만 묻는다."""
    lines = "- 별빛체험: 12월 {}일\n- 하늘체험: 12월 {}일"
    def differences(data, **_):
        found = []
        for name in ("별빛체험", "하늘체험"):
            old = [dict(line=n, value="12월 30일") for doc in data["others"] for n, line in doc["lines"]
                   if f"{name}: 12월 30일" in line]
            new = [dict(line=n, value="12월 29일") for n, line in data["new"]["lines"]
                   if f"{name}: 12월 29일" in line]
            if new and old:
                found.append(doc_compare.Difference(what=name, new=new, old=old, closed=False))
        return found, []
    monkeypatch.setattr(doc_compare, "compare", differences)
    room = [seed.CLASS_STAR]
    upload(db_client, lines.format(30, 30), seed.TEACHER, room, doc_type="schedule", display_title="[TEST] 일정")
    if first_checked:
        entry.sweep(datetime.now(KST), "api")
    monkeypatch.setattr(jobs, "dispatch", lambda *args: None)
    doc = upload(db_client, lines.format(29, 29), seed.TEACHER, room, display_title="[TEST] 안내")
    for _ in range(2):
        entry.sweep(datetime.now(KST), "api")
        assert sorted(c["label"] for c in show(db_client, doc)["conflicts"]) == ["별빛체험", "하늘체험"]
    assert alerts(seeded_db) == [seed.TEACHER]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""SELECT conflicts->0->>'what',count(*) FROM event_checks
            WHERE classroom_id IS NULL GROUP BY 1 ORDER BY 1""")).all() == [("별빛체험", 1), ("하늘체험", 1)]
        assert not conn.scalar(text("SELECT count(*) FROM event_checks WHERE classroom_id IS NOT NULL"))


@pytest.mark.parametrize("checked", [True, False])
def test_legacy_event_question_stays_visible_until_moved(db_client, seeded_db, reader, checked):
    from uuid import uuid5
    from app.modules.cards import commands as cards
    from app.modules.orchestration import review_actions, store
    from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RoleResult, Scope, WorkItem
    from tests.integration.db.test_a_dispatch_store import deadline

    doc = upload(db_client, "하늘체험은 12월 30일이에요.", seed.TEACHER, [seed.CLASS_STAR])
    with seeded_db.begin() as conn:
        scope = Scope(seed.ORG, seed.CLASS_STAR, seed.DIRECTOR, datetime.now(KST).date())
        event = Incident(seed.ORG, uuid5(UUID(doc), str(seed.CLASS_STAR)), "event_check", UUID(doc), 1, None, scope, "[TEST]")
        root = store.enqueue(conn, seed.ORG, event)
        keys = [root]
        if checked:
            claim = store.claim(conn, seed.ORG, root, deadline(conn))
            item = WorkItem(1, "event_check")
            key, = store.register_items(conn, seed.ORG, claim, (item,))
            keys.append(key)
            claim = store.claim(conn, seed.ORG, key, deadline(conn))
            draft = CardDraft("director_report", "event_check", dict(summary="[TEST] 하늘체험 날짜를 확인해 주세요"))
            store.complete(conn, seed.ORG, claim, RoleResult(item, cards=(draft,), holds=(Hold(HoldCode.DATE_CONFLICT, "하늘체험 날짜"),)))
            cards.save_review(conn, seed.ORG, key, draft)
    for _ in range(2):
        entry.sweep(datetime.now(KST), "api")
        legacy, = [t for t in tasks(db_client) if t["id"] == doc]
        assert legacy["what"] == "장부로 옮기기 전 원문을 확인해 주세요"
        reports = review_actions.listing(users.get_user(seed.DIRECTOR), None, None, 1, 100)["items"]
        if checked:
            report, = [r for r in reports if r["target"]["source_id"] == doc]
            assert "하늘체험" in report["reason"] and not report["allowed_actions"]
    # 이관 명령이 완료한 뒤에만 사라진다. 아직 없는 장부 읽기 배정을 시험이 대신 실행하지 않는다.
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_dispatch SET status='done' WHERE id=ANY(:ids)"), dict(ids=keys))
        conn.execute(text("UPDATE agent_reviews SET status='done' WHERE dispatch_id=ANY(:ids)"), dict(ids=keys))
    assert not [t for t in tasks(db_client) if t["id"] == doc]


def test_calendar_and_reminders_follow_the_chosen_day(db_client, seeded_db, reader, monkeypatch):
    line = "- 재롱잔치: 2032년 12월 {}일"
    monkeypatch.setattr(doc_compare, "compare", lambda data, **_: ([doc_compare.Difference(
        what="재롱잔치", closed=False, new=[dict(line=1, value="2032년 12월 21일")],
        old=[dict(line=n, value="2032년 12월 20일") for d in data["others"] for n, x in d["lines"] if "20일" in x])]
        if "21일" in str(data["new"]) and "20일" in str(data["others"]) else [], []))
    upload(db_client, line.format(20), doc_type="schedule", display_title="[TEST] 일정")
    doc = upload(db_client, line.format(21), display_title="[TEST] 안내")

    def seen():
        shown = db_client.get(BASE + "/calendar", headers=headers(seed.TEACHER),
                              params={"from": "2032-12-01", "to": "2032-12-31"}).json()["items"]
        with seeded_db.connect() as conn:
            bodies = conn.scalars(text("SELECT body FROM notifications WHERE dedupe_key LIKE 'calendar:%'")).all()
        return {(e["date"], e["conflict"]) for e in shown}, {b[:10] for b in bodies}

    assert seen() == ({("2032-12-20", True), ("2032-12-21", True)}, set())
    assert choose(db_client, doc, show(db_client, doc)["conflicts"][0]["id"], "old").status_code == 200
    days_shown, reminded = seen()
    assert days_shown == {("2032-12-20", False)} and len(reminded) == 1


def test_backfill_releases_held_documents_in_upload_order(db_client, seeded_db, reader, monkeypatch):
    monkeypatch.setattr(jobs, "dispatch", lambda *args: None)
    first, second = upload(db_client, OLD), upload(db_client, NEW)
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM agent_dispatch"))
        conn.execute(text("UPDATE documents SET status='conflict_pending' WHERE id=:id"), dict(id=second))
    looked = backfill()  # 원마다 건수만 보고 아무것도 안 바꾼다
    assert looked[seed.ORG]["released"] == 1 and looked[seed.ORG]["waiting"] == looked[seed.ORG]["total"]
    assert show(db_client, second)["status"] == "conflict_pending" and not reader
    counts = backfill(seed.ORG, apply=True)[seed.ORG]
    assert counts["done"] == counts["total"] and show(db_client, second)["status"] == "active"
    assert [c["other_document_id"] for c in show(db_client, second)["conflicts"]] == [first]
    assert backfill(seed.ORG, apply=True)[seed.ORG]["existing"] == counts["total"] and not backfill()[seed.ORG]["waiting"]
