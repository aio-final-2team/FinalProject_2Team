"""[TEST] M132: 특정 아이의 최근 알림장·관찰 기록(근황) 도구와 권한·타 아이 비노출을 확인해요."""

import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.schedule import KST
from app.core.staff_ask import DIRECTOR_TASKS, OTHER_ALLERGY_NOTE
from app.mock import seed, store
from app.mock.records import Note, NoteInput
from app.modules.documents.tools import STAFF_TASKS, StaffToolbox
from tests.integration.api.helpers import BASE


@pytest.fixture(params=["mock", "db"])
def recent_backend(request, monkeypatch, _reset_store):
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


def _add_record(mode, child_id, classroom_id, body, days_ago=0, deleted=False, org_id=seed.ORG, author_id=seed.TEACHER):
    day = datetime.now(KST).date() - timedelta(days=days_ago)
    rid = uuid4()
    now = datetime.now(KST) - timedelta(days=days_ago)
    if mode == "mock":
        store.state().daily_records[rid] = {
            "id": rid, "org_id": org_id, "classroom_id": classroom_id, "child_id": child_id,
            "note_date": day, "body": body, "author_id": author_id,
            "created_at": now, "deleted_at": now if deleted else None,
        }
    else:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO daily_records (id, org_id, classroom_id, child_id, note_date, body, author_id, created_at, deleted_at)
                VALUES (:id, :org, :room, :child, :day, :body, :author, :at, :del_at)
            """), {"id": rid, "org": org_id, "room": classroom_id, "child": child_id, "day": day,
                   "body": body, "author": author_id, "at": now, "del_at": now if deleted else None})
    return rid


def _add_note(mode, child_id, classroom_id, child_text, status="sent", days_ago=0, org_id=seed.ORG):
    day = datetime.now(KST).date() - timedelta(days=days_ago)
    iid, nid = uuid4(), uuid4()
    now = datetime.now(KST) - timedelta(days=days_ago)
    content = {"items": [{"key": "day", "label": "오늘 하루", "value": "겨울 만들기 활동을 했어요."},
                         {"key": "child", "label": "아이 모습", "value": child_text}]}
    if mode == "mock":
        entry = next((i for i in store.state().note_inputs.values()
                      if i.org_id == org_id and i.classroom_id == classroom_id and i.note_date == day), None)
        if entry is None:
            entry = NoteInput(id=iid, org_id=org_id, classroom_id=classroom_id, note_date=day,
                              activities="겨울 만들기", supplies="없음", author_id=seed.TEACHER, created_at=now)
            store.state().note_inputs[iid] = entry
        note = Note(id=nid, org_id=org_id, input_id=entry.id, child_id=child_id, note_date=day,
                    content=content, status=status, created_at=now,
                    sent_at=now if status == "sent" else None)
        store.state().notes[nid] = note
    else:
        with transaction() as conn:
            entry = conn.execute(text("""
                SELECT id FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:room AND note_date=:day
            """), {"org": org_id, "room": classroom_id, "day": day}).scalar_one_or_none()
            if entry is None:
                conn.execute(text("""
                    INSERT INTO daily_note_inputs (id, org_id, classroom_id, note_date, activities, supplies, draft_status, author_id)
                    VALUES (:id, :org, :room, :day, '겨울 만들기', '없음', 'succeeded', :author)
                """), {"id": iid, "org": org_id, "room": classroom_id, "day": day, "author": seed.TEACHER})
                entry = iid
            conn.execute(text("""
                INSERT INTO daily_notes (id, org_id, input_id, child_id, note_date, status, content, confirmed_by, confirmed_at, sent_at, created_at)
                VALUES (:id, :org, :inp, :child, :day, :status, CAST(:content AS jsonb), :conf_by, :conf_at, :sent, :at)
            """), {"id": nid, "org": org_id, "inp": entry, "child": child_id, "day": day, "status": status,
                   "content": json.dumps(content, ensure_ascii=False),
                   "conf_by": seed.TEACHER if status in ("ready", "sent") else None,
                   "conf_at": now if status in ("ready", "sent") else None,
                   "sent": now if status == "sent" else None, "at": now})
    return nid


def _gather_task(monkeypatch, task_name, *, child=None, classroom=None, calls=None):
    seen = []

    class ToolPicker:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            seen.append((self.role, user))
            if self.role == "GATHER":
                if calls is not None:
                    return {"calls": calls, "done": True}
                args = {"task": task_name}
                if child is not None:
                    args["child"] = child
                if classroom is not None:
                    args["classroom"] = classroom
                return {"calls": [{"tool": "open_task", "args": args}], "done": True}
            if self.role == "CHECKER":
                return {"passed": True, "issues": []}
            return {"text": "", "evidence": [], "no_evidence": True, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", ToolPicker)
    return seen


def test_child_recent_tool_spec_and_existing_tool_names():
    assert "child_recent" in STAFF_TASKS
    assert "child_recent" in DIRECTOR_TASKS
    assert "child_recent" in STAFF_TASKS["notes"]
    assert [spec["name"] for spec in StaffToolbox(lambda *_: []).specs()] == ["documents", "open_task"]


def test_teacher_child_recent_shows_only_named_child_notes_and_observations(
    recent_backend, client, teacher, monkeypatch
):
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 블록 쌓기에 집중했어요.", days_ago=0)
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 친구와 양보하며 놀았어요.", days_ago=5)
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 지워진 관찰", days_ago=1, deleted=True)
    _add_record(recent_backend, seed.CHILD_OTHER, seed.CLASS_SUN, "[TEST] 바다 다른 반 관찰", days_ago=0, author_id=seed.TEACHER_OTHER)
    _add_note(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘이가 크리스마스 카드를 열심히 만들었어요.", status="sent", days_ago=7)
    _add_note(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 오늘 초안", status="needs_check", days_ago=0)
    _add_note(recent_backend, seed.CHILD_OTHER, seed.CLASS_SUN, "[TEST] 바다 다른 반 알림장", status="sent", days_ago=3)

    seen = _gather_task(monkeypatch, "child_recent", child="하늘")
    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이 요즘 어때?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "task_keys" not in body or "notes" not in body["task_keys"]
    ans = body["answer"]
    assert "하늘" in ans
    assert "블록 쌓기에 집중했어요." in ans
    assert "친구와 양보하며 놀았어요." in ans
    assert "크리스마스 카드를 열심히 만들었어요." in ans
    assert "오늘 알림장 초안: 확인이 필요해요." in ans
    assert "지워진 관찰" not in ans
    assert "바다" not in ans and "다른 반" not in ans
    # 아이 기록 원문은 AI 모델에 보내지 않는다
    assert all("블록 쌓기" not in u and "크리스마스 카드" not in u for _, u in seen)


def test_named_child_question_never_opens_whole_class_notes_card(
    recent_backend, client, teacher, monkeypatch
):
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 그림 그리기 좋아했어요.", days_ago=2)
    _add_note(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 최근 보낸 알림장 내용이에요.", status="sent", days_ago=6)

    # AI가 한 아이 근황(child_recent)을 고르면 반 전체 초안 카드(notes)가 아니라 그 아이 기록만 답한다
    _gather_task(monkeypatch, "child_recent", child="하늘")
    r = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이 요즘 어때?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "task_keys" not in body or "notes" not in body["task_keys"]
    assert "그림 그리기 좋아했어요." in body["answer"]
    assert "최근 보낸 알림장 내용이에요." in body["answer"]

    # 다른 반 아이 이름으로 child_recent가 골라지면 차단한다
    _gather_task(monkeypatch, "child_recent", child="바다")
    r_other = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "바다 요즘 어때?"})
    assert r_other.status_code == 200, r_other.text
    assert r_other.json()["answer"] == OTHER_ALLERGY_NOTE
    assert "task_keys" not in r_other.json() or "notes" not in r_other.json()["task_keys"]


def test_child_recent_enforces_classroom_scope_and_missing_name(
    recent_backend, client, teacher, monkeypatch
):
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 하늘 관찰", days_ago=1)
    _add_record(recent_backend, seed.CHILD_OTHER, seed.CLASS_SUN, "[TEST] 바다 비밀 관찰", days_ago=1, author_id=seed.TEACHER_OTHER)
    _add_note(recent_backend, seed.CHILD_OTHER, seed.CLASS_SUN, "[TEST] 바다 비밀 알림장", status="sent", days_ago=2)

    # 1) 다른 반 아이는 기존 규칙대로 차단
    _gather_task(monkeypatch, "child_recent", child="바다")
    r_other = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "바다 최근 근황 알려줘"})
    assert r_other.status_code == 200
    assert r_other.json()["answer"] == OTHER_ALLERGY_NOTE
    assert "비밀" not in r_other.json()["answer"]

    # 2) 우리 반 + 다른 반 함께 물으면 우리 반만 보여 주고 다른 반은 안내
    _gather_task(monkeypatch, "child_recent", calls=[
        {"tool": "open_task", "args": {"task": "child_recent", "child": "하늘"}},
        {"tool": "open_task", "args": {"task": "child_recent", "child": "바다"}},
    ])
    r_both = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이랑 바다 요즘 어때?"})
    assert r_both.status_code == 200
    assert "하늘 관찰" in r_both.json()["answer"]
    assert "비밀" not in r_both.json()["answer"]
    assert OTHER_ALLERGY_NOTE in r_both.json()["answer"]

    # 3) 아이 이름 없이 물으면 어느 아이인지 묻고 다른 아이 기록을 뿌리지 않는다
    _gather_task(monkeypatch, "child_recent")
    r_none = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "요즘 애들 어때?"})
    assert r_none.status_code == 200
    assert "어느 아이" in r_none.json()["answer"]
    assert "하늘 관찰" not in r_none.json()["answer"]

    # 4) 맡은 반 없는 보조 교사는 차단
    _gather_task(monkeypatch, "child_recent", child="하늘")
    aide_token = client.post(f"{BASE}/auth/login", json={"login_id": "teacher03", "password": seed.DEMO_PASSWORD}).json()["access_token"]
    r_aide = client.post(f"{BASE}/staff/ask", headers={"Authorization": f"Bearer {aide_token}"}, json={"question": "하늘이 요즘 어때?"})
    assert r_aide.status_code == 200
    assert r_aide.json()["answer"] == OTHER_ALLERGY_NOTE
    assert "하늘 관찰" not in r_aide.json()["answer"]


def test_director_can_read_own_org_child_recent_but_not_other_org(
    recent_backend, client, director, monkeypatch
):
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 원장 조회 하늘 관찰", days_ago=2)
    _add_note(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 원장 조회 하늘 알림장", status="sent", days_ago=4)
    _add_note(recent_backend, seed.CHILD_OTHER, seed.CLASS_SUN, "[TEST] 원장 조회 바다 알림장", status="sent", days_ago=3)

    _gather_task(monkeypatch, "child_recent", child="하늘", classroom="별빛반")
    r_star = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "별빛반 하늘이 최근 알림장 근황 알려줘"})
    assert r_star.status_code == 200, r_star.text
    assert "원장 조회 하늘 관찰" in r_star.json()["answer"]
    assert "원장 조회 하늘 알림장" in r_star.json()["answer"]
    assert "바다" not in r_star.json()["answer"]

    _gather_task(monkeypatch, "child_recent", child="바다")
    r_sun = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "바다 요즘 어때?"})
    assert r_sun.status_code == 200, r_sun.text
    assert "원장 조회 바다 알림장" in r_sun.json()["answer"]
    assert "하늘" not in r_sun.json()["answer"]

    # 원장도 아이 이름 없이 물으면 어느 아이인지 묻고, 다른 원 아이는 찾지 않는다
    _gather_task(monkeypatch, "child_recent")
    r_empty = client.post(f"{BASE}/staff/ask", headers=director, json={"question": "아이 최근 근황 알려줘"})
    assert r_empty.status_code == 200 and "어느 아이" in r_empty.json()["answer"]


def test_teacher_expired_assignment_empty_history_and_whole_class_notes_unchanged(
    recent_backend, client, teacher, monkeypatch
):
    # 기록이 없는 아이는 31일 동안 없다는 안내만
    _gather_task(monkeypatch, "child_recent", child="하늘")
    r_none = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이 요즘 어때?"})
    assert r_none.status_code == 200 and "남긴 관찰 기록이나 보낸 알림장이 아직 없어요" in r_none.json()["answer"]

    # 아이 이름 없이 반 전체 알림장 초안을 물으면 기존대로 task_keys=["notes"]를 연다
    _gather_task(monkeypatch, "notes")
    r_cls = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "알림장 초안 확인해 줘"})
    assert r_cls.status_code == 200 and r_cls.json().get("task_keys") == ["notes"]

    # 담당 기간(valid_to)이 지난 담임은 차단
    _add_record(recent_backend, seed.CHILD, seed.CLASS_STAR, "[TEST] 만료 담임 비노출 관찰", days_ago=0)
    yesterday = datetime.now(KST).date() - timedelta(days=1)
    if recent_backend == "mock":
        for row in store.state().classroom_staff:
            if row.user_id == seed.TEACHER:
                row.valid_to = yesterday
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE classroom_staff SET valid_to=:day WHERE user_id=:u"),
                         {"day": yesterday, "u": seed.TEACHER})
    _gather_task(monkeypatch, "child_recent", child="하늘")
    r_exp = client.post(f"{BASE}/staff/ask", headers=teacher, json={"question": "하늘이 요즘 어때?"})
    assert r_exp.status_code == 200
    assert r_exp.json()["answer"] == OTHER_ALLERGY_NOTE
    assert "만료 담임 비노출" not in r_exp.json()["answer"]

