"""[TEST] ASKPAGE 검토 1·2번(child_recent AI 선택·명단 대조·동명이인·권한 + waiting_state 우선순위) 회귀 시험."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.request_rules import waiting_state
from app.core.schedule import KST
from app.core.staff_ask import OTHER_ALLERGY_NOTE
from app.mock import seed, store
from app.mock.records import Note, NoteInput
from app.modules.documents.tools import StaffToolbox
from tests.integration.api.helpers import BASE


@pytest.fixture(params=["mock", "db"])
def ask_backend(request, monkeypatch, _reset_store):
    mode = request.param
    if mode == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.accounts import accounts, refresh_tokens
        from app.modules.consents import consents
        from app.modules.documents import staff_ask
    else:
        from app.mock import accounts, consents, refresh_tokens, staff_ask
        users = store
        store.state().documents.clear()
        store.state().chunks.clear()
    for name, mod in dict(
        users=users, accounts=accounts, refresh_tokens=refresh_tokens,
        staff_ask=staff_ask, consents=consents,
    ).items():
        monkeypatch.setattr(backend, name, mod)
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    return mode


def _add_child(mode, classroom_id, display_name, org_id=seed.ORG):
    cid = uuid4()
    if mode == "mock":
        store.state().children[cid] = store.Child(cid, org_id, classroom_id, display_name, [])
    else:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO children (id, org_id, classroom_id, display_name)
                VALUES (:id, :org, :room, :name)
            """), {"id": cid, "org": org_id, "room": classroom_id, "name": display_name})
    return cid


def _add_room(mode, name, org_id=seed.ORG):
    rid = uuid4()
    if mode == "mock":
        store.state().classrooms[rid] = store.Room(rid, org_id, name)
    else:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO classrooms (id, org_id, name, age_group, school_year)
                VALUES (:id, :org, :name, 4, 2026)
            """), {"id": rid, "org": org_id, "name": name})
    return rid


def _add_record(mode, child_id, classroom_id, body, days_ago=0, org_id=seed.ORG, author_id=seed.TEACHER):
    day = datetime.now(KST).date() - timedelta(days=days_ago)
    rid = uuid4()
    now = datetime.now(KST) - timedelta(days=days_ago)
    if mode == "mock":
        store.state().daily_records[rid] = {
            "id": rid, "org_id": org_id, "classroom_id": classroom_id, "child_id": child_id,
            "note_date": day, "body": body, "author_id": author_id,
            "created_at": now, "deleted_at": None,
        }
    else:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO daily_records (id, org_id, classroom_id, child_id, note_date, body, author_id, created_at)
                VALUES (:id, :org, :room, :child, :day, :body, :author, :at)
            """), {"id": rid, "org": org_id, "room": classroom_id, "child": child_id, "day": day,
                   "body": body, "author": author_id, "at": now})
    return rid


def _add_care(mode, child_id, classroom_id, title="[TEST] 감기약 5ml", org_id=seed.ORG):
    if mode == "mock":
        from app.mock import request_actions
        parent = store.get_user(seed.PARENT)
        store.state().children[child_id].guardian_ids = [seed.PARENT]
        request_actions.create(
            parent, type="medication", body=title, child_id=child_id,
            medication_name="감기약", medication_dose="5ml", medication_time="점심 후",
            care_date=datetime.now(KST).date(), client_request_id=str(uuid4()),
            previous_request_id=None, trace_id="test",
        )
    else:
        rid = uuid4()
        now = datetime.now(KST)
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO requests (id, org_id, classroom_id, child_id, requester_id, client_request_id, type, title, body, status,
                                      care_date, care_detail, created_at, updated_at)
                VALUES (:id, :org, :room, :child, :req, :crid, 'medication', :title, :title, 'received', :day,
                        CAST(:detail AS jsonb), :at, :at)
            """), {"id": rid, "org": org_id, "room": classroom_id, "child": child_id, "req": seed.PARENT,
                   "crid": str(uuid4()), "title": title, "day": now.date(),
                   "detail": json.dumps({"medication_name": "감기약", "medication_dose": "5ml", "medication_time": "점심 후"}, ensure_ascii=False),
                   "at": now})


def _gather_calls(monkeypatch, calls):
    seen = []

    class Picker:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            seen.append((self.role, user))
            if self.role == "GATHER":
                return {"calls": calls, "done": True}
            if self.role == "CHECKER":
                return {"passed": True, "issues": []}
            return {"text": "", "evidence": [], "no_evidence": True, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", Picker)
    return seen


def test_review1_notes_is_not_overridden_when_child_name_appears_in_everyday_phrase(
    ask_backend, client, teacher, monkeypatch
):
    """[TEST] 1-1: '하늘 보고 왔어요. 오늘 알림장 초안 확인해 줘'에서 AI가 notes를 고르면 코드가 child_recent로 바꾸지 않아요."""
    _add_record(ask_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 관찰 기록", days_ago=0)
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "notes"}}])

    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘 보고 왔어요. 오늘 알림장 초안 확인해 줘"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("task_keys") == ["notes"], f"AI가 고른 notes를 덮어쓰면 안 돼요: {body}"
    assert "하늘 관찰 기록" not in body["answer"]


def test_review1_notes_not_blocked_when_other_class_name_appears_in_question(
    ask_backend, client, teacher, monkeypatch
):
    """[TEST] 1-2: 다른 반 아이 이름이 문장에 섞여도 AI가 반 전체 notes를 고르면 정상으로 notes 카드를 열어요."""
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "notes"}}])
    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "오늘 바다랑 산책했는데 오늘 알림장 초안 확인해 줘"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("task_keys") == ["notes"]
    assert OTHER_ALLERGY_NOTE not in body["answer"]


def test_review1_child_recent_uses_ai_picked_child_only_not_other_mentioned_child(
    ask_backend, client, teacher, monkeypatch
):
    """[TEST] 1-2: '가온이랑 친한 하늘이 요즘 어때?'에서 AI가 하늘만 고르면 가온 기록은 섞이지 않아요."""
    gaon = _add_child(ask_backend, seed.CLASS_STAR, "가온")
    _add_record(ask_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 최근 놀이", days_ago=0)
    _add_record(ask_backend, gaon, seed.CLASS_STAR, "[TEST] 가온 비공개 기록", days_ago=0)
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "하늘"}}])

    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "가온이랑 친한 하늘이 요즘 어때?"})
    assert r.status_code == 200, r.text
    ans = r.json()["answer"]
    assert "하늘 최근 놀이" in ans
    assert "가온 비공개 기록" not in ans


def test_review1_teacher_asking_other_classroom_homonym_is_blocked(
    ask_backend, client, teacher, monkeypatch
):
    """[TEST] 1-3: 별빛반 담임(우리 반 하늘 있음)이 '햇님반 하늘이 요즘 어때?'를 물으면 우리 반 하늘을 내주지 않고 막아요."""
    sun_haneul = _add_child(ask_backend, seed.CLASS_SUN, "하늘")
    _add_record(ask_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 별빛반 하늘 기록", days_ago=0)
    _add_record(ask_backend, sun_haneul, seed.CLASS_SUN, "[TEST] 햇님반 하늘 기록", days_ago=0, author_id=seed.TEACHER_OTHER)
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "하늘", "classroom": "햇님반"}}])

    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "햇님반 하늘이 요즘 어때?"})
    assert r.status_code == 200, r.text
    ans = r.json()["answer"]
    assert ans == OTHER_ALLERGY_NOTE
    assert "별빛반 하늘 기록" not in ans
    assert "햇님반 하늘 기록" not in ans


def test_review1_same_name_children_asks_instead_of_dumping_records(
    ask_backend, client, teacher, director, monkeypatch
):
    """[TEST] 1-4: 같은 이름이 둘이면 기록을 쏟지 않고 물어봐요. 반 이름이 다르면 반 이름 전체 대조로 좁혀요."""
    # 같은 반(별빛반)에 하늘이 2명 -> 담임이 물으면 물어보고 기록 미노출
    second_star = _add_child(ask_backend, seed.CLASS_STAR, "하늘")
    _add_record(ask_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 첫째 하늘 기록", days_ago=0)
    _add_record(ask_backend, second_star, seed.CLASS_STAR, "[TEST] 둘째 하늘 기록", days_ago=0)
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "하늘"}}])

    r_same = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이 요즘 어때?"})
    assert r_same.status_code == 200, r_same.text
    ans_same = r_same.json()["answer"]
    assert "2명" in ans_same
    assert "첫째 하늘 기록" not in ans_same and "둘째 하늘 기록" not in ans_same

    # 반 이름이 '햇살 1반'·'별빛 1반'처럼 끝말('1반')이 겹쳐도 전체 반 이름만 대조해요
    r1 = _add_room(ask_backend, "햇살 1반")
    r2 = _add_room(ask_backend, "별빛 1반")
    k1 = _add_child(ask_backend, r1, "서준")
    k2 = _add_child(ask_backend, r2, "서준")
    _add_record(ask_backend, k1, r1, "[TEST] 햇살 1반 서준 기록", days_ago=0)
    _add_record(ask_backend, k2, r2, "[TEST] 별빛 1반 서준 기록", days_ago=0)

    # 반 이름 없이 물으면 어느 반인지 물어봐요
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "서준"}}])
    r_ask_room = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "서준이 요즘 어때?"})
    assert r_ask_room.status_code == 200
    ans_ask = r_ask_room.json()["answer"]
    assert "2명" in ans_ask and "햇살 1반" in ans_ask and "별빛 1반" in ans_ask
    assert "햇살 1반 서준 기록" not in ans_ask and "별빛 1반 서준 기록" not in ans_ask

    # '별빛 1반' 명시 시 '1반' 끝말로 햇살 1반 서준이 섞이지 않아요
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "서준", "classroom": "별빛 1반"}}])
    r_only_r2 = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "별빛 1반 서준이 요즘 어때?"})
    assert r_only_r2.status_code == 200
    ans_r2 = r_only_r2.json()["answer"]
    assert "별빛 1반 서준 기록" in ans_r2
    assert "햇살 1반 서준 기록" not in ans_r2


def test_review1_director_care_not_regex_filtered_by_everyday_word_matching_child_name(
    ask_backend, client, director, monkeypatch
):
    """[TEST] 1-1: 원장이 '오늘 하늘 보고 왔어요. 투약 요청 있어?'라고 물으면 원 전체 투약이 나와요."""
    _add_care(ask_backend, seed.CHILD_OTHER, seed.CLASS_SUN, title="[TEST] 바다 해열제 3ml")
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "care"}}])

    r = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "오늘 하늘 보고 왔어요. 투약 요청 있어?"})
    assert r.status_code == 200, r.text
    assert "바다" in r.json()["answer"] and "해열제" in r.json()["answer"]


def test_review1_open_task_spec_accepts_optional_child_and_classroom():
    """[TEST] open_task 도구는 기존 8개 도구 이름을 지키면서 child·classroom 선택 인자를 받아요."""
    box = StaffToolbox(lambda *_: [])
    spec = next(s for s in box.specs() if s["name"] == "open_task")
    assert "child" in spec["args"] and "classroom" in spec["args"]
    box.call("open_task", {"task": "child_recent", "child": "하늘", "classroom": "별빛반"})
    assert "child_recent" in box.opened
    assert box.child_picks["child_recent"] == [{"child": "하늘", "classroom": "별빛반"}]


def test_review2_and_4_waiting_state_checks_not_my_turn_before_on_hold():
    """[TEST] 2·4-4번: 다른 선생님 담당이면서 보류(on_hold)인 카드는 원 담임에게 '보류'가 아니라 'other_teacher'로 보여요."""
    me = SimpleNamespace(id=seed.TEACHER, role="teacher")
    card_id = uuid4()
    other_held = [{
        "card_id": card_id,
        "kind": "consult_slots",
        "status": "on_hold",
        "assignee_id": seed.TEACHER_OTHER,
        "assignee_role": "teacher",
        "has_proposed": False,
    }]
    assert waiting_state(me, "consultation", "awaiting_review", other_held) == ("other_teacher", card_id)
    assert waiting_state(me, "consultation", "on_hold", other_held) == ("other_teacher", card_id)

    director_held = [{**other_held[0], "assignee_id": seed.DIRECTOR, "assignee_role": "director"}]
    assert waiting_state(me, "consultation", "awaiting_review", director_held) == ("director_review", card_id)
    assert waiting_state(me, "consultation", "on_hold", director_held) == ("director_review", card_id)

    # 내가 직접 보류한 카드는 그대로 on_hold
    my_held = [{**other_held[0], "assignee_id": seed.TEACHER}]
    assert waiting_state(me, "consultation", "awaiting_review", my_held) == ("on_hold", card_id)
    assert waiting_state(me, "consultation", "on_hold", my_held) == ("on_hold", card_id)


def test_review1_child_arg_with_room_prefix_and_particle_and_unknown_director_name(
    ask_backend, client, teacher, director, monkeypatch
):
    """[TEST] 1-3·1-4 경계: AI가 '별빛반 하늘이'처럼 반+조사를 함께 넣어도 명단 대조가 되고, 원에 없는 이름은 되묻지 않고 명단 없음으로 답해요."""
    _add_record(ask_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 별빛반 하늘 관찰", days_ago=0)
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "별빛반 하늘이"}}])
    r = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "별빛반 하늘이 요즘 어때?"})
    assert r.status_code == 200, r.text
    assert "별빛반 하늘 관찰" in r.json()["answer"]

    # 원장이 우리 원에 없는 아이를 물으면 '아이 이름을 함께 알려 주세요' 대신 명단에 없음을 안내
    _gather_calls(monkeypatch, [{"tool": "open_task", "args": {"task": "child_recent", "child": "민수"}}])
    r_unknown = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "민수 요즘 어때?"})
    assert r_unknown.status_code == 200, r_unknown.text
    assert "명단에 없어요" in r_unknown.json()["answer"]
    assert "이름을 함께 알려 주세요" not in r_unknown.json()["answer"]

    # 담임이 우리 원에 없는 이름을 물으면 다른 반/타 원 존재 여부를 새지 않게 기존 차단 안내 유지
    r_teacher_unknown = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "민수 요즘 어때?"})
    assert r_teacher_unknown.status_code == 200
    assert r_teacher_unknown.json()["answer"] == OTHER_ALLERGY_NOTE


def test_review1_documents_and_child_recent_together_informs_writer_and_checker(monkeypatch):
    """[TEST] 1-5: documents와 child_recent를 같이 부르면 답 쓰기·검사 AI에 handled_by_server가 정상 전달돼요."""
    from app.core import staff_ask

    seen = []

    class Model:
        def json(self, system, user):
            payload = json.loads(user)
            if "tools" in payload:
                return {
                    "calls": [
                        {"tool": "documents", "args": {"doc_type": "notice", "query": "준비물"}},
                        {"tool": "open_task", "args": {"task": "child_recent", "child": "하늘"}},
                    ],
                    "done": True,
                }
            seen.append(payload)
            if "draft" in payload:
                return {"passed": True, "issues": [], "rest": False}
            return {"text": "앞치마예요.", "evidence": [{"chunk_id": 1, "quote": "앞치마"}], "no_evidence": False, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_a, **_k: Model())
    chunk = {"chunk_id": 1, "content": "준비물은 앞치마", "score": 1.0, "title": "안내"}
    roster = [{"id": seed.CHILD, "display_name": "하늘", "classroom_id": seed.CLASS_STAR, "classroom_name": "별빛반", "in_scope": True}]
    day = datetime.now(KST).date()
    result = staff_ask.respond(
        "준비물이랑 하늘이 요즘 어때?",
        lambda *_: [chunk],
        {1: {"title": "안내"}},
        Model(),
        Model(),
        roster=roster,
        recent=lambda rows: [{"child_id": rows[0]["id"], "child_name": "하늘", "observations": [(day, "[TEST] 잘 놀아요")], "notes": []}],
    )
    assert len(seen) == 2
    assert all("아이 기록에서" in p.get("handled_by_server", "") for p in seen)
    assert "앞치마예요." in result["answer"]
    assert "잘 놀아요" in result["answer"]

