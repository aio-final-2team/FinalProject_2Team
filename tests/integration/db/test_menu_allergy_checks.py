"""[TEST] 식단에 알레르기 음식이 있는 날: 담임에게만 확인이 뜨고, 확인하면 원래 글이 그대로 나가요."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core import config, users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import menu_allergy, stub_writer
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes, set_writer

MARK, CHILD = "알레르기 메모가 있는 아이예요.", str(seed.CHILD)


@pytest.fixture
def teacher(db_client):
    return {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}


def put_menu(engine, lunch, content=None):
    today = datetime.now(KST).date()
    with engine.begin() as conn:
        conn.execute(text("UPDATE documents SET effective_from=:day WHERE id=:id"), {"id": seed.MENU, "day": today})
        conn.execute(text("UPDATE document_chunks SET content=:content WHERE document_id=:id"), {"id": seed.MENU,
            "content": content or f"| 날짜 | 점심 |\n| --- | --- |\n| {today:%m-%d}(오늘) | {lunch} |\n| {today + timedelta(days=1):%m-%d}(내일) | 땅콩조림④ |"})


@pytest.fixture
def open_day(monkeypatch):
    """주말에 돌려도 오늘을 여는 날로 봐요. 선생님이 확인한 쉬는 날은 그대로 따라요."""
    monkeypatch.setattr(menu_allergy, "school_day", lambda day, closed: not any(s <= day <= (e or s) for s, e in closed))


def remember(engine, content, category="알레르기", status="confirmed", extra=None):
    data = {**({"category": category} if category else {}), **(extra or {})}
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
    put_menu(seeded_db, "쌀밥, 달걀말이①")
    remember(seeded_db, "달걀 알레르기가 있어요.")
    seen = []
    set_writer(monkeypatch, lambda payload: seen.append(json.dumps(payload, ensure_ascii=False)) or stub_writer.write(payload))
    response = draft(db_client, teacher, supplies="없음", child_memos=[{"child_id": CHILD, "memo": "점심을 맛있게 다 먹었어요"}])
    first = flagged(notes(db_client, teacher))
    assert set(first) == {CHILD} and "점심 '달걀말이'에 달걀이 들어 있어요." in first[CHILD]["problem"]

    again = db_client.post(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}/regenerate", headers=teacher)
    assert again.status_code in (200, 202), again.text
    listed = notes(db_client, teacher)
    second = flagged(listed)
    assert set(second) == {CHILD} and second[CHILD]["id"] != first[CHILD]["id"]
    assert len(seen) == 2 and not any(MARK in text_ or "들어 있어요" in text_ for text_ in seen)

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
    (dict(content="달걀 알레르기가 있어요."), "쌀밥, 미역국"),
    (dict(content="달걀 알레르기가 있어요.", status="pending"), "달걀말이①"),
    (dict(content="달걀 알레르기가 있어요.", extra={"superseded_by": 1}), "달걀말이①"),
    (dict(content="달걀을 좋아해요.", category=None), "달걀말이①"),
    (dict(content="달걀 먹고 약을 먹어요.", category="투약"), "달걀말이①")])
def test_other_days_and_other_memos_stay_quiet(db_client, teacher, seeded_db, caplog, memo, lunch):
    put_menu(seeded_db, lunch)
    remember(seeded_db, **memo)
    draft(db_client, teacher)
    assert not flagged(notes(db_client, teacher))
    assert "식단 알레르기 확인" not in caplog.text  # 오류로 못 본 것과 안 걸린 것을 가려요.


def test_uncategorized_allergy_memo_and_morning_snack_table_are_used(db_client, teacher, seeded_db, monkeypatch):
    put_menu(seeded_db, "쌀밥, 미역국")
    from app.maintenance.classify_care_notes import run

    remember(seeded_db, "복숭아 알레르기가 있어요.", category=None)
    monkeypatch.setenv("LLM_MODEL_MEMORY", "test")
    monkeypatch.setattr("app.modules.memories.memories.ask", lambda *args: dict(category="알레르기", items=["복숭아"]))
    assert run(apply=True)["updated"] == 1
    today = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        for number, (snack, days) in enumerate((("복숭아", 2), ("사과", 40))):
            key = conn.scalar(text("""INSERT INTO documents (org_id,title,doc_type,source,effective_from,ingest_status,content_sha256)
                VALUES (:org,'[TEST] 오전 간식표','menu','virtual',:day,'succeeded',:sha) RETURNING id"""),
                {"org": seed.ORG, "day": today - timedelta(days=days), "sha": f"snack-{number}"})
            conn.execute(text("INSERT INTO document_chunks (document_id,org_id,chunk_index,content) VALUES (:id,:org,0,:content)"),
                         {"id": key, "org": seed.ORG, "content":
                          f"| 요일 | 오전 간식 |\n| --- | --- |\n| {'월화수목금토일'[today.weekday()]} | {snack} |"})
    draft(db_client, teacher)
    assert "오전 간식 '복숭아'에 복숭아가 들어 있어요." in flagged(notes(db_client, teacher))[CHILD]["problem"]


UNREAD = "식단표에서 오늘 식단을 찾지 못해 알레르기 음식은 맞춰 보지 못했어요."


def sideways(today):
    """날짜가 옆으로 놓인 식단표예요. 지금 코드는 이 모양을 못 읽어요."""
    return (f"| 구분 | {today:%m-%d}(오늘) | {today + timedelta(days=1):%m-%d}(내일) |\n| --- | --- | --- |\n"
            "| 점심 | 쌀밥, 새우튀김⑨ | 쌀밥, 미역국 |")


def test_unread_menu_tells_teacher_only_for_allergy_children(db_client, teacher, seeded_db, open_day):
    today = datetime.now(KST).date()
    put_menu(seeded_db, None, sideways(today))
    remember(seeded_db, "새우 알레르기가 있어요.")
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    found = flagged(listed)
    assert set(found) == {CHILD} and found[CHILD]["problem"] == f"{MARK} {UNREAD} 오늘 먹은 음식을 직접 확인해 주세요."
    assert found[CHILD]["kind"] == "sensitive"
    assert next(n for n in listed if n["child_id"] == CHILD)["status"] == "needs_check"
    # 못 읽은 것은 알레르기 메모가 없는 아이 알림장에는 아무것도 안 붙여요.
    assert all(UNREAD not in json.dumps(n["open_checks"], ensure_ascii=False) for n in listed if n["child_id"] != CHILD)


@pytest.mark.parametrize("case", ["no_memo", "closed"])
def test_closed_day_and_no_allergy_memo_stay_quiet(db_client, teacher, seeded_db, open_day, caplog, case):
    today = datetime.now(KST).date()
    put_menu(seeded_db, None, sideways(today))
    if case == "closed":  # 쉬는 날은 급식이 없어 못 읽어도 표시하지 않아요.
        remember(seeded_db, "새우 알레르기가 있어요.")
        with seeded_db.begin() as conn:
            conn.execute(text("""INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,confirmed_by)
                VALUES (:org,:doc,'[TEST] 겨울방학',:day,:day,true,:who)"""),
                         dict(org=seed.ORG, doc=seed.NOTICE, day=today, who=seed.DIRECTOR))
    draft(db_client, teacher)
    assert not flagged(notes(db_client, teacher))
    assert f"reason={'closed' if case == 'closed' else 'unread'}" in caplog.text


@pytest.mark.parametrize("broken", ["memo", "menu", "no_menu"])
def test_failure_keeps_drafting_and_logs_without_memo_text(db_client, teacher, seeded_db, monkeypatch, caplog, broken, open_day):
    put_menu(seeded_db, "달걀말이①")
    remember(seeded_db, "달걀 알레르기가 있어요.")
    if broken == "memo":
        monkeypatch.setattr(menu_allergy, "load_allergy_notes",
                            lambda conn, *_: conn.execute(text("SELECT '달걀 알레르기'::int")))
    elif broken == "menu":
        monkeypatch.setattr(menu_allergy, "day_meals", lambda *_: 1 / 0)
    else:
        with seeded_db.begin() as conn:
            conn.execute(text("DELETE FROM documents WHERE id=:id"), {"id": seed.MENU})
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    found = flagged(listed)
    # 식단을 읽다 멈추면 못 읽은 것과 같아요. 메모를 못 읽으면 누가 알레르기인지 몰라 아무도 표시하지 않아요.
    assert len(listed) == 20 and ({c["problem"] for c in found.values()} == {f"{MARK} {UNREAD} 오늘 먹은 음식을 직접 확인해 주세요."}
                                  if broken == "menu" else not found)
    logs = [r.getMessage() for r in caplog.records if "식단 알레르기 확인" in r.getMessage()]
    assert logs and "달걀" not in " ".join(logs)
