"""[TEST] 저녁이나 주말에만 되는 보호자는 까닭을 알고, 같은 후보를 되풀이해 받지 않고 선생님께 여쭤볼 수 있어요."""
from datetime import datetime

import pytest
from sqlalchemy import text

from app import backend
from app.core.config import settings
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import slots
from app.modules.requests import commands
from tests.integration.api.helpers import BASE, err
from tests.integration.db.test_a_reply import run, run_all
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_consultations import auth
from tests.integration.db.test_fx_fail_replies import request, split

EVENING = {"after": "19:00", "before": "19:30"}
SATURDAY = {"weekdays": [5], "after": "10:00", "before": "10:30"}
BODY = "[TEST] 퇴근 후 저녁 7시쯤 상담할 수 있을까요?"
BOOKING_LIMIT = "앱 예약과 화상 방은 원 상담 시간 안에서만 만들 수 있어요."


@pytest.fixture
def ai(monkeypatch):
    """AI가 읽었다고 칠 값이에요. 시험마다 바꿔 넣어요. 화면이 부르는 길(backend가 감싼 부분)로 불러요."""
    answer = {"wish": EVENING}
    monkeypatch.setattr(slots, "read_preference", lambda *_, **__: answer["wish"])
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    return answer


def asked(engine, body=BODY, mode="video"):
    rid = request(engine, body, kind="consultation")
    with engine.begin() as conn:
        conn.execute(text("UPDATE requests SET consult_mode=:mode WHERE id=:id"), dict(mode=mode, id=rid))
    run(engine, rid, split(body, kind="consultation"))
    return rid


def seen(client, rid):
    return client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()


def starts(view):
    return [datetime.fromisoformat(s["period"]["start"]).astimezone(KST) for s in view["consultation"]["slots"]]


def choose(client, rid, **body):
    return client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=dict(none_fit=True, **body))


def teacher_card(client, rid):
    items = client.get(f"{BASE}/cards", headers=auth(seed.TEACHER), params=dict(size=100)).json()["items"]
    found = [client.get(f"{BASE}/cards/{c['id']}", headers=auth(seed.TEACHER)).json() for c in items if c["kind"] == "reply_draft"]
    card, = [c for c in found if c["request"] and c["request"]["id"] == str(rid)]
    return card


@pytest.mark.parametrize("wish", [EVENING, SATURDAY])
def test_first_answer_has_the_reason_and_times_to_pick(seeded_db, db_client, ai, wish):
    ai["wish"] = wish
    view = seen(db_client, asked(seeded_db))
    talk, times = view["consultation"], starts(view)
    assert view["request"]["status"] == "needs_info" and len(times) == 3
    assert talk["outside_hours"] and talk["open_hours"] == dict(opens="09:00", closes="18:00")
    assert talk["requested_mode"] == "video" and not talk["asked_teacher"] and talk["question"] is None
    assert all(settings.work_hours[0] <= t.time() < settings.work_hours[1] and t.weekday() < 5 for t in times)
    if wish is SATURDAY:  # 금요일 저녁이 아니라 등원일 오전이에요
        assert all(t.hour < 12 for t in times)


@pytest.mark.parametrize("words", [None, "[TEST] 저녁 6시 반 이후 화상만 돼요"])
def test_asking_the_teacher_reaches_the_inbox_and_the_answer_comes_back(seeded_db, db_client, ai, words):
    rid = asked(seeded_db)
    sent = choose(db_client, rid, ask_teacher=True, **({"preferred_times": words} if words else {}))
    assert sent.status_code == 200 and sent.json()["slots"] == [] and sent.json()["request"]["status"] == "awaiting_review"
    view = seen(db_client, rid)
    assert view["consultation"]["asked_teacher"] and view["consultation"]["slots"] == []
    assert [w["text"] for w in view["consultation"]["wishes"]] == ([words] if words else [])
    err(choose(db_client, rid, ask_teacher=True), 409, "INVALID_TRANSITION")

    card = teacher_card(db_client, rid)
    problems = [i["problem"] for i in card["card"]["check_result"]["issues"]]
    assert "19:00~19:30 · 화상" in problems[0] and problems[1] == BOOKING_LIMIT
    answer = db_client.post(f"{BASE}/cards/{card['card']['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
        version=card["card"]["version"], decision="edit_approve", edited_content={"text": "[TEST] 수요일 저녁에 전화드릴게요."}))
    assert answer.status_code == 200, answer.text
    view = seen(db_client, rid)
    assert view["messages"][-1]["body"] == "[TEST] 수요일 저녁에 전화드릴게요."
    assert view["request"]["status_label"] == "선생님 글을 확인해 주세요"
    assert not view["consultation"]["asked_teacher"] and view["consultation"]["question"] is None
    assert view["timeline"][-1]["label"] == "선생님 글을 확인해 주세요"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT body FROM notifications WHERE request_id=:id AND kind='needs_info' ORDER BY id DESC LIMIT 1"),
                           dict(id=rid)) == "선생님 글을 확인해 주세요"
    row, = [r for r in db_client.get(f"{BASE}/requests", headers=auth(seed.PARENT), params=dict(size=100)).json()["items"] if r["id"] == str(rid)]
    assert row["next_action"] == "선생님 글을 확인해 주세요"


@pytest.mark.parametrize("way", ["button", "message"])
def test_saying_it_again_goes_to_the_teacher_instead_of_later_dates(seeded_db, db_client, ai, way):
    rid = asked(seeded_db)
    ai["wish"] = SATURDAY
    again = "[TEST] 토요일 오전 10시는요?"
    if way == "button":
        assert choose(db_client, rid, preferred_times=again).status_code == 200
    else:
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, again)
        run_all(seeded_db, rid, split(BODY, dict(work_type="consultation", quote=again, continues=True), kind="consultation"))
    view = seen(db_client, rid)
    assert view["consultation"]["asked_teacher"] and not [s for s in view["consultation"]["slots"] if s["status"] == "proposed"]
    assert "토요일 10:00~10:30 · 화상" in teacher_card(db_client, rid)["card"]["check_result"]["issues"][0]["problem"]


def test_a_wish_inside_open_hours_still_gets_new_times(seeded_db, db_client, ai):
    rid = asked(seeded_db)
    ai["wish"] = {"after": "10:00", "before": "11:00"}
    assert choose(db_client, rid, preferred_times="[TEST] 그럼 오전 10시요").status_code == 200
    view = seen(db_client, rid)
    assert starts(view) and not view["consultation"]["outside_hours"]
    assert view["request"]["status"] == "needs_info" and not view["consultation"]["asked_teacher"]


def test_the_question_is_shown_when_every_time_is_taken(seeded_db, db_client, ai):
    ai["wish"] = {}
    rid = asked(seeded_db, "[TEST] 상담하고 싶어요.", mode=None)
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            VALUES (:org,:teacher,tstzrange(now(),now()+interval '30 days','[)'),'class')"""), dict(org=ORG, teacher=seed.TEACHER))
    ai["wish"] = {"part_of_day": "am"}
    assert choose(db_client, rid, preferred_times="[TEST] 오전이요").status_code == 200
    view = seen(db_client, rid)
    assert view["consultation"]["question"] == "맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요." and view["consultation"]["slots"] == []
    assert view["request"]["status_label"] == "정보가 더 필요해요"


@pytest.mark.parametrize("body", [dict(ask_teacher=True), dict(ask_teacher=True, slot_ids=[1]),
                                  dict(none_fit=True, ask_teacher=True, preferred_times="  "), dict(none_fit=True)])
def test_ask_teacher_needs_none_fit(seeded_db, db_client, ai, body):
    rid = asked(seeded_db)
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=body).status_code == 422
