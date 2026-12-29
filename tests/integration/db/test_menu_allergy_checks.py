"""[TEST] 식단에 알레르기 음식이 있는 날: 담임에게만 확인이 뜨고, 확인하면 원래 글이 그대로 나가요."""

import json
from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import text

from app.core import config, users, db
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import menu_questions
from app.modules.documents.menu_jobs import insert
from app.modules.daily_notes import menu_allergy, stub_writer
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes, set_writer

MARK, CHILD = "알레르기 메모가 있는 아이예요.", str(seed.CHILD)


@pytest.fixture
def teacher(db_client):
    return {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}


def put_menu(engine, lunch, *numbers, meal="점심", status="pending"):
    day = datetime.now(KST).date()
    with engine.begin() as conn:
        insert(conn, seed.ORG, seed.MENU, [dict(day=day, meal=meal, status=status,
            dishes=[dict(name=lunch, marks="", numbers=list(numbers))], legend={}, evidence={})])


@pytest.fixture(autouse=True)
def open_day(monkeypatch):
    monkeypatch.setattr(menu_allergy, "school_day", lambda day, closed: not any(s <= day <= (e or s) for s, e in closed))

    def ask(site, system, data, about, **kwargs):
        assert not db.holding() and "알레르기" not in str(data)
        if site == "음식 이름 읽기":
            assert set(data) == {"items", "foods"}
            return {"foods": [dict(food=f["food"], items=[]) for f in data["foods"]]}
        assert site == "품목 잇기" and set(data) == {"item", "names"}
        return {"names": ["난류"], "beyond": False} if data["item"] == "달걀" else {"names": [], "beyond": True}

    monkeypatch.setattr(menu_questions, "ask", ask)
    monkeypatch.setattr(menu_allergy, "settings", replace(config.settings, daily_note_writer="graph"))


def remember(engine, content, category="알레르기", status="confirmed", extra=None, items=("달걀",)):
    data = {**({"category": category} if category else {}), "items": items, **(extra or {})}
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO memories (org_id,owner_id,child_id,kind,content,structured,confirm_status)
            VALUES (:org,:owner,:child,'care_note',:content,CAST(:data AS jsonb),:status)"""),
            dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD, content=content, data=json.dumps(data), status=status))


def flagged(items):
    return {n["child_id"]: c for n in items for c in n["open_checks"] if c["problem"].startswith(MARK)}


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_check_blocks_until_teacher_confirms_and_never_reaches_guardian_or_ai(
        db_client, teacher, seeded_db, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    put_menu(seeded_db, "달걀말이", 1)
    remember(seeded_db, "달걀 알레르기가 있어요.")
    seen = []
    set_writer(monkeypatch, lambda payload: seen.append(json.dumps(payload, ensure_ascii=False)) or stub_writer.write(payload))
    response = draft(db_client, teacher, supplies="없음", child_memos=[{"child_id": CHILD, "memo": "점심을 맛있게 다 먹었어요"}])
    first = flagged(notes(db_client, teacher))
    assert set(first) == {CHILD} and "점심 ‘달걀말이’에 ①난류 표시가 있어요" in first[CHILD]["problem"]

    again = db_client.post(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}/regenerate", headers=teacher)
    assert again.status_code in (200, 202), again.text
    listed = notes(db_client, teacher)
    second = flagged(listed)
    assert set(second) == {CHILD} and second[CHILD]["id"] != first[CHILD]["id"]
    assert len(seen) == 2 and not any(MARK in text_ or "난류 표시" in text_ for text_ in seen)

    note = next(n for n in listed if n["child_id"] == CHILD)
    assert MARK not in json.dumps(note["content"], ensure_ascii=False)
    def press(row):  # 글은 보내지 않고 확인만 눌러요.
        return db_client.patch(f"{BASE}/daily-notes/{row['id']}", headers=teacher, json={
            "resolved_checks": [c["id"] for c in row["open_checks"]], "confirm": True})

    assert db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={"confirm": True}).status_code == 409
    assert all(press(row).status_code == 200 for row in listed if row is not note)
    blocked = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert blocked.status_code == 409 and [b["child_id"] for b in blocked.json()["error"]["details"]["blocked"]] == [CHILD]
    assert press(note).status_code == 200
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json()["sent_count"] == 20

    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    got = db_client.get(BASE + "/daily-notes", headers=parent, params={"date": batch()["note_date"]})
    mine = next(n for n in got.json()["items"] if n["child_id"] == CHILD)
    assert [(i["key"], i["value"]) for i in mine["content"]["items"]] == [(i["key"], i["value"]) for i in note["content"]["items"]]
    assert mine["open_checks"] == [] and MARK not in got.text


@pytest.mark.parametrize("memo,lunch", [
    (dict(content="달걀 알레르기가 있어요."), "미역국"),
    (dict(content="달걀 알레르기가 있어요.", status="pending"), "달걀말이①"),
    (dict(content="달걀 알레르기가 있어요.", extra={"superseded_by": 1}), "달걀말이①"),
    (dict(content="달걀을 좋아해요.", category=None, extra={"category_checked": True}), "달걀말이①"),
    (dict(content="달걀 먹고 약을 먹어요.", category="투약"), "달걀말이①")])
def test_other_days_and_other_memos_stay_quiet(db_client, teacher, seeded_db, caplog, memo, lunch):
    put_menu(seeded_db, lunch, *([1] if "①" in lunch else [5]))
    remember(seeded_db, **memo)
    draft(db_client, teacher)
    assert not flagged(notes(db_client, teacher))
    assert "식단 알레르기 확인" not in caplog.text  # 오류로 못 본 것과 안 걸린 것을 가려요.


def test_uncategorized_memo_waits_for_its_items(db_client, teacher, seeded_db, monkeypatch):
    """종류가 비어 있던 옛 메모는 품목을 읽기 전엔 담임이 확인하고, 읽고 나면 그 품목으로 대조해요."""
    from app.maintenance.classify_care_notes import run

    put_menu(seeded_db, "복숭아", meal="오전 간식")
    put_menu(seeded_db, "미역국")
    remember(seeded_db, "복숭아 알레르기가 있어요.", category=None, items=None)
    draft(db_client, teacher)
    assert "품목 확인 필요" in flagged(notes(db_client, teacher))[CHILD]["problem"]
    monkeypatch.setenv("LLM_MODEL_MEMORY", "test")
    monkeypatch.setattr("app.modules.memories.memories.ask", lambda *args: dict(category="알레르기", items=["복숭아"]))
    assert run(apply=True)["updated"] == 1
    with seeded_db.begin() as conn:
        entry = conn.execute(text("SELECT * FROM daily_note_inputs ORDER BY created_at DESC LIMIT 1")).mappings().one()
        pairs, issue = menu_allergy.snapshot(conn, entry, [seed.CHILD])[seed.CHILD]
    assert not issue and {(p.meal, p.item, p.dish) for p in pairs} == {
        ("오전 간식", "복숭아", "복숭아"), ("점심", "복숭아", "미역국")}


def test_other_meals_are_checked_and_an_answered_word_is_asked_once(db_client, teacher, seeded_db, monkeypatch):
    put_menu(seeded_db, "미역국", 5)
    put_menu(seeded_db, "빵", 1, meal="오전 간식")
    remember(seeded_db, "달걀 알레르기")
    draft(db_client, teacher)
    assert "오전 간식 ‘빵’에 ①난류" in flagged(notes(db_client, teacher))[CHILD]["problem"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT * FROM menu_item_links")).one() == ("달걀", ["난류"], False)
        assert conn.execute(text("SELECT * FROM menu_name_reads")).one() == ("달걀", "미역국", "대두", False)
    monkeypatch.setattr(menu_questions, "ask", lambda *args, **kwargs: 1 / 0)
    again = {("달걀", dish, ("대두",), tuple(menu_questions.NAMES)) for dish in ("미역국", "두부")}
    assert menu_questions.learn(again) == {"달걀": (("난류",), False), ("달걀", "미역국", "대두"): False}


@pytest.mark.parametrize("case", ["absent", "unread", "unknown", "changed", "timeout"])
def test_missing_or_changed_data_requires_teacher(db_client, teacher, seeded_db, monkeypatch, case):
    if case != "absent":
        put_menu(seeded_db, "쌀밥", 5, status="unread" if case == "unread" else "pending")
    remember(seeded_db, "달걀 알레르기", items=None if case == "unknown" else ["달걀"])
    if case == "timeout":
        monkeypatch.setattr(menu_questions, "ask", lambda *args, **kwargs: 1 / 0)
    if case == "changed":
        def writing(payload):
            put_menu(seeded_db, "우유", meal="오후 간식")
            return stub_writer.write(payload)
        set_writer(monkeypatch, writing)
    draft(db_client, teacher)
    found = flagged(notes(db_client, teacher))
    assert set(found) == {CHILD} and "확인" in found[CHILD]["problem"]
    if case == "unknown":
        assert "품목 확인 필요" in found[CHILD]["problem"]
    if case == "changed":  # 바뀐 식사로 나가고, 담임이 고친 것으로 세지 않아요.
        with seeded_db.connect() as conn:
            rows = conn.execute(text("SELECT content->'items', ai_original->'items' FROM daily_notes")).all()
        assert rows and all(now == drafted and any("우유" in i["value"] for i in now if i["key"] == "meal")
                            for now, drafted in rows)


@pytest.mark.parametrize("served", [False, True])
def test_closed_day_checks_only_a_menu_that_is_in_the_note(db_client, teacher, seeded_db, served):
    """쉬는 날에는 식단이 없다고 묻지 않는다. 방학 돌봄 식단이 알림장에 들어가면 평소처럼 확인한다."""
    remember(seeded_db, "달걀 알레르기가 있어요.")
    if served:
        put_menu(seeded_db, "달걀말이", 1)
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,confirmed_by)
            VALUES (:org,:doc,'[TEST] 겨울방학',:day,:day,true,:who)"""),
                     dict(org=seed.ORG, doc=seed.NOTICE, day=datetime.now(KST).date(), who=seed.DIRECTOR))
    draft(db_client, teacher)
    assert set(flagged(notes(db_client, teacher))) == ({CHILD} if served else set())


def test_lookup_error_keeps_drafting_and_logs_without_memos(db_client, teacher, seeded_db, monkeypatch, caplog):
    monkeypatch.setattr(menu_allergy, "load_allergy_items", lambda conn, *_: conn.execute(text("SELECT '달걀 알레르기'::int")))
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    assert len(listed) == 20 and all(any("직접 확인" in c["problem"] for c in r["open_checks"]) for r in listed)
    assert "식단 알레르기 확인 실패" in caplog.text and "달걀" not in caplog.text
