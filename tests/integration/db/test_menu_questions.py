"""[TEST] 번호로 못 가리는 품목만 식단을 올린 사람에게 한 장으로 묻고, 그 답을 그날 알림장에서 써요."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core import users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import answer, menu_book, menu_check, menu_questions
from app.modules.documents.menu_jobs import insert
from tests.integration.db.test_daily_notes_runner import BASE, draft, notes
from tests.integration.db.test_menu_allergy_checks import CHILD, flagged, open_day as open_day, remember

MENU = f"{BASE}/documents/{seed.MENU}"


def auth(key):
    return {"Authorization": "Bearer " + issue_token(users.get_user(key))}


def day(ahead=0):
    return datetime.now(KST).date() + timedelta(days=ahead)


def lunch(ahead, *foods):
    return dict(day=day(ahead), meal="점심", status="pending", legend={}, evidence={},
                dishes=[dict(name=name, marks="", numbers=numbers) for name, numbers in foods])


def book(engine, *rows):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM menu_book WHERE org_id=:org AND document_id=:doc"), dict(org=seed.ORG, doc=seed.MENU))
        insert(conn, seed.ORG, seed.MENU, list(rows))


@pytest.fixture
def asked(seeded_db, monkeypatch):
    """어제·오늘·내일 식단이 있는 자료와, 19가지에 없는 키위를 조심하는 아이."""
    sent = []

    def ask(site, system, data, about, **options):
        sent.append((site, data))
        if site == "음식 추천":
            return {"picks": [n for n, name in data["foods"] if name == "과일화채"]}
        if site == "음식 이름 읽기":
            return {"foods": [dict(food=f["food"], items=data["items"] if "말이" in f["name"] else []) for f in data["foods"]]}
        return {"names": ["난류"], "beyond": False} if data["item"] == "달걀" else {"names": [], "beyond": True}

    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(menu_questions, "ask", ask)
    book(seeded_db, lunch(-1, ("어제죽", [5])), lunch(0, ("과일화채", []), ("미역국", [5])), lunch(1, ("미역국", [5])))
    remember(seeded_db, "키위 알레르기", items=["키위"])
    return sent


def review(client, key=seed.DIRECTOR):
    return client.get(MENU, headers=auth(key)).json()["document"]["menu_review"]


def waiting(client):
    return [(t["id"], t["count"]) for t in client.get(BASE + "/overview", headers=auth(seed.DIRECTOR)).json()["menu_tasks"]["questions"]]


def reply(client, question, choose, key=seed.DIRECTOR):
    return client.put(MENU + "/menu/allergies", headers=auth(key), json={"answers": [dict(item=question["item"], foods=[
        dict(day=f["day"], meal=f["meal"], name=f["name"], answer=choose(f["name"])) for f in question["foods"]])]})


@pytest.mark.parametrize("choose,shown", [
    (lambda name: "yes" if name == "과일화채" else "no", "점심 ‘과일화채’에 키위 재료가 들어가요"),
    (lambda name: "no", None), (lambda name: "unknown", "직접 확인해 주세요"), (None, "직접 확인해 주세요")])
def test_one_sheet_is_answered_once_and_used_on_the_day(db_client, seeded_db, asked, choose, shown):
    assert review(db_client)["questions"] is None and not waiting(db_client)  # 추천을 고르기 전에는 준비 중이에요
    menu_questions.refresh(seed.ORG)
    [question] = review(db_client)["questions"]
    assert question["item"] == "키위" and question["suggested"] == ["과일화채"]
    assert [(f["day"], f["name"]) for f in question["foods"]] == [
        (str(day()), "과일화채"), (str(day()), "미역국"), (str(day(1)), "미역국")]  # 어제 음식은 안 물어요
    assert waiting(db_client) == [(str(seed.MENU), 1)]
    calls = len(asked)
    if choose:
        saved = reply(db_client, question, choose)
        assert saved.status_code == 200, saved.text
        assert {f["answer"] for f in saved.json()["menu_review"]["questions"][0]["foods"]} <= {"yes", "no", "unknown"}
        # 모른다고 한 음식은 알게 될 때까지 원장 할 일에 남아요
        assert waiting(db_client) == ([(str(seed.MENU), 1)] if choose("과일화채") == "unknown" else [])
    menu_questions.sweep()
    draft(db_client, auth(seed.TEACHER))
    assert len(asked) == calls  # 잇기와 추천은 한 번씩만 불러요
    found = flagged(notes(db_client, auth(seed.TEACHER)))
    assert set(found) == ({CHILD} if shown else set()) and (not shown or shown in found[CHILD]["problem"])


def test_new_memo_adds_its_item_and_only_changed_food_is_asked_again(db_client, seeded_db, asked):
    menu_questions.refresh(seed.ORG)
    assert reply(db_client, review(db_client)["questions"][0], lambda name: "no").status_code == 200
    remember(seeded_db, "딸기 알레르기", items=["딸기"])
    remember(seeded_db, "달걀 알레르기", items=["달걀"])
    menu_questions.sweep()
    assert [q["item"] for q in review(db_client)["questions"]] == ["딸기", "키위"]  # 달걀은 번호로 알 수 있어요
    assert waiting(db_client) == [(str(seed.MENU), 1)]
    book(seeded_db, lunch(0, ("과일화채", []), ("미역국", [5])), lunch(1, ("잡채", [5])))
    # 새 음식의 이름을 읽는 동안만 준비 중이고, 답할 일은 그대로 남아요
    assert review(db_client)["questions"] is None and waiting(db_client) == [(str(seed.MENU), 2)]
    menu_questions.refresh(seed.ORG)
    kiwi = review(db_client)["questions"][1]
    assert {(f["day"], f["name"]): f["answer"] for f in kiwi["foods"] if f["absent"] is None} == {
        (str(day()), "과일화채"): "no", (str(day()), "미역국"): "no", (str(day(1)), "잡채"): None}
    assert waiting(db_client) == [(str(seed.MENU), 2)]
    stale = dict(kiwi, foods=[dict(kiwi["foods"][0], name="없는 음식")])
    assert reply(db_client, stale, lambda name: "no").status_code == 409


def served(client, key, **scope):
    """[(음식 이름, 알려 준 줄)]. 어제부터 내일까지예요."""
    items = client.get(BASE + "/meals", headers=auth(key), params={"from": str(day(-1)), "to": str(day(1)), **scope}).json()["items"]
    return {item["date"]: [(line["item"], line["answer"], line["foods"]) for meal in item["meals"] for line in meal.get("allergy", [])]
            for item in items}


def test_menu_screens_say_what_is_still_unknown_only_for_the_own_child(db_client, seeded_db, asked, monkeypatch):
    monkeypatch.setattr(menu_book, "school_day", lambda *args: True)
    remember(seeded_db, "달걀 알레르기", items=["달걀"])
    book(seeded_db, lunch(-1, ("어제죽", [5])), lunch(0, ("과일화채", []), ("계란국", [1])), lunch(1, ("미역국", [5])))
    menu_questions.refresh(seed.ORG)
    today, tomorrow = str(day()), str(day(1))
    mine, room = dict(child_id=str(seed.CHILD)), dict(classroom_id=str(seed.CLASS_STAR))
    before = {str(day(-1)): [], today: [("달걀", "yes", ["계란국"]), ("키위", "unknown", ["과일화채", "계란국"])], tomorrow: [("키위", "unknown", ["미역국"])]}
    # 이미 먹은 날은 안 알리고, 번호로 아는 것과 모르는 것을 함께 알려요
    assert served(db_client, seed.PARENT, **mine) == served(db_client, seed.TEACHER, **room) == served(db_client, seed.DIRECTOR) == before
    [kiwi] = [q for q in review(db_client)["questions"] if q["item"] == "키위"]
    said = {"과일화채": "yes", "계란국": "no", "미역국": "unknown"}
    assert reply(db_client, kiwi, said.get).status_code == 200
    after = {str(day(-1)): [], today: [("달걀", "yes", ["계란국"]), ("키위", "yes", ["과일화채"])], tomorrow: [("키위", "unknown", ["미역국"])]}
    assert served(db_client, seed.PARENT, **mine) == served(db_client, seed.TEACHER, **room) == after
    with seeded_db.begin() as conn:  # 같은 반 다른 집의 품목은 보호자에게 안 보여요
        conn.execute(text("UPDATE memories SET child_id=(SELECT id FROM children WHERE classroom_id=:room AND id<>:child LIMIT 1) WHERE child_id=:child AND kind='care_note'"),
                     dict(room=seed.CLASS_STAR, child=seed.CHILD))
    assert not any(served(db_client, seed.PARENT, **mine).values())
    assert served(db_client, seed.TEACHER, **room) == after


def test_fixing_the_menu_prepares_the_sheet_right_away_and_keeps_answers(db_client, seeded_db, asked, monkeypatch):
    monkeypatch.setattr(menu_check, "extract", lambda **data: [lunch(0, ("떡볶이", [6]))])
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM menu_book"))
    remember(seeded_db, "달걀 알레르기", items=["달걀"])
    when = f"{day().month}/{day().day}"
    doc = db_client.post(BASE + "/documents", headers=auth(seed.DIRECTOR),
                         files={"file": ("[TEST] 식단.txt", f"{when} 점심은 떡볶이⑥, 잡채⑤".encode(), "text/plain")},
                         data={"visibility": "all", "doc_type": "menu", "effective_from": str(day())}).json()["document"]
    url = f"{BASE}/documents/{doc['id']}"

    def sheet():
        return db_client.get(url, headers=auth(seed.DIRECTOR)).json()["document"]["menu_review"]

    [kiwi] = sheet()["questions"]
    answers = [dict(item="키위", foods=[dict(day=str(day()), meal="점심", name="떡볶이", answer="no")])]
    assert db_client.put(url + "/menu/allergies", headers=auth(seed.DIRECTOR), json={"answers": answers}).status_code == 200
    fixed = db_client.put(url + "/menu", headers=auth(seed.DIRECTOR), json=dict(
        version=[r["id"] for r in sheet()["rows"]], legend=[], rows=[dict(
            day=str(day()), meal="점심", when=when, label="점심", foods=[["떡볶이", "⑥"], ["잡채", "⑤"]])]))
    assert fixed.status_code == 200, fixed.text
    [kiwi] = sheet()["questions"]  # 5분마다 도는 점검이 없어도 준비가 끝나 있어요
    assert {f["name"]: f["answer"] for f in kiwi["foods"]} == {"떡볶이": "no", "잡채": None}


def test_a_food_whose_number_was_left_out_is_asked_with_that_number(db_client, seeded_db, asked):
    remember(seeded_db, "달걀 알레르기", items=["달걀"])
    book(seeded_db, lunch(0, ("김말이", [5]), ("미역국", [5])), lunch(1, ("미역국", [5])))
    menu_questions.refresh(seed.ORG)
    [egg] = [q for q in review(db_client)["questions"] if q["item"] == "달걀"]
    assert [(f["name"], f["absent"]) for f in egg["foods"]] == [("김말이", "난류 번호(①)")]
    read = [data for site, data in asked if site == "음식 이름 읽기"]
    assert len(read) == 2 and read[0] == read[1] and len(read[0]["foods"]) == 2  # 겹친 음식은 하나로, 두 번 따로 읽어요
    menu_questions.sweep()
    assert [data for site, data in asked if site == "음식 이름 읽기"] == read
    draft(db_client, auth(seed.TEACHER))
    assert "직접 확인해 주세요" in flagged(notes(db_client, auth(seed.TEACHER)))[CHILD]["problem"]


def test_only_the_uploader_and_director_see_items_and_never_whose(db_client, seeded_db, asked):
    menu_questions.refresh(seed.ORG)
    payload = review(db_client)
    names = [c["display_name"] for c in (seed.CHILDREN if hasattr(seed, "CHILDREN") else [])] + ["하늘", "별빛반", "키위 알레르기"]
    assert not any(name in str(payload["questions"]) for name in names)
    assert all(set(data) <= {"item", "names", "foods", "items"} and not any(name in str(data) for name in names) for _, data in asked)
    assert review(db_client, seed.TEACHER)["questions"] == []
    question = payload["questions"][0]
    assert reply(db_client, question, lambda name: "no", seed.TEACHER).status_code == 403
    assert reply(db_client, question, lambda name: "no", seed.PARENT).status_code == 403
    assert review(db_client, seed.PARENT) is None
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET uploaded_by=:who WHERE id=:doc"), dict(who=seed.TEACHER, doc=seed.MENU))
        conn.execute(text("""INSERT INTO document_classrooms(org_id,document_id,classroom_id) VALUES (:org,:doc,:room)"""),
                     dict(org=seed.ORG, doc=seed.MENU, room=seed.CLASS_STAR))
    assert review(db_client, seed.TEACHER)["questions"][0]["item"] == "키위"
    assert reply(db_client, question, lambda name: "no", seed.TEACHER).status_code == 200


def test_failed_ai_still_asks_and_reading_a_file_prepares_the_sheet(db_client, seeded_db, asked, monkeypatch):
    monkeypatch.setattr(menu_questions, "ask", lambda *args, **options: 1 / 0)
    monkeypatch.setattr(menu_check, "extract", lambda **data: [lunch(0, ("떡볶이", [6]))])
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM menu_book"))
    remember(seeded_db, "달걀 알레르기", items=["달걀"])
    doc = db_client.post(BASE + "/documents", headers=auth(seed.DIRECTOR),
                         files={"file": ("[TEST] 식단.txt", "점심은 떡볶이⑥".encode(), "text/plain")},
                         data={"visibility": "all", "doc_type": "menu", "effective_from": str(day())}).json()["document"]
    found = db_client.get(f"{BASE}/documents/{doc['id']}", headers=auth(seed.DIRECTOR)).json()["document"]["menu_review"]
    assert [(q["item"], q["suggested"]) for q in found["questions"]] == [("달걀", []), ("키위", [])]
