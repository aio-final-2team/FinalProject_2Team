"""[TEST] 문서에 없는 교사 준비물은 확인 없이 초안에 남아요."""
import pytest

from tests.integration.api.test_daily_notes import note_backend  # noqa: F401
from tests.integration.api.test_resources import draft, note_list


@pytest.fixture(autouse=True)
def _documents_follow_note_backend(note_backend, monkeypatch):  # noqa: F811
    """DB 판은 문서도 DB에 올려야 알림장이 그 문서를 읽어요."""
    if note_backend == "db":
        from app import backend
        from app.modules.documents import documents

        monkeypatch.setattr(backend, "documents", documents)


@pytest.mark.parametrize("supplies", ["[TEST] 우리 반 여벌 수건", "12/22", "가" * 600, "없음"])
def test_teacher_supplies_without_matching_document(client, teacher, note_backend, supplies):  # noqa: F811
    response = draft(client, teacher, supplies=supplies)
    assert response.status_code == 202, response.text
    notes = note_list(client, teacher).json()["items"]
    assert len(notes) == 20
    for note in notes:
        assert not any(c["item_key"] == "supplies" for c in note["open_checks"])
        lines = [line for line in note["content"]["items"] if line["key"] == "supplies"]
        if supplies == "없음":
            assert lines == []
            continue
        assert len(lines) == 1 and lines[0]["value"] == supplies
        assert lines[0]["source"]["type"] == "teacher_input"


@pytest.mark.parametrize("days", [1, 0])
def test_teacher_supplies_stay_as_written_without_outside_ai(client, teacher, director, note_backend, days):  # noqa: F811
    """바깥 AI를 쓰지 않는 환경은 통신문을 읽지 못해요. 날짜가 같든 다르든 선생님 글을 그대로 두고 판단한 척하지 않아요."""
    from datetime import timedelta
    from app.mock import store
    from tests.integration.api.test_resources import upload
    event = store.now().date()
    other = event + timedelta(days=days)
    response = upload(client, director, content=(f"{event.month}월 {event.day}일({'월화수목금토일'[event.weekday()]}) "
                                                "현장학습 — 도시락을 챙겨 주세요").encode())
    assert response.status_code == 202, response.text
    supplies = f"현장학습 날 도시락 챙겨 보내 주세요 {other.month}/{other.day}"
    assert draft(client, teacher, supplies=supplies).status_code == 202
    for note in note_list(client, teacher).json()["items"]:
        assert not any(c["item_key"] == "supplies" and c["kind"] == "date_check" and "통신문" in c["problem"] for c in note["open_checks"])
        assert [line["value"] for line in note["content"]["items"] if line["key"] == "supplies"] == [supplies]


@pytest.mark.parametrize("mode", ["edit_missing", "edit_empty", "send_missing", "regenerate", "correct_missing"])
def test_teacher_original_survives_edit_regeneration_and_send(client, teacher, parent, note_backend, mode):  # noqa: F811
    from copy import deepcopy
    from uuid import UUID
    import json
    from sqlalchemy import text
    from app.core.db import transaction
    from app.mock import seed, store
    from tests.integration.api.helpers import BASE
    from tests.integration.api.test_daily_notes import confirm_all, batch
    sentence = "[TEST] 여벌 수건\n개인 물통"
    input_id = draft(client, teacher, supplies=sentence).json()["input_id"]
    target = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    content = deepcopy(target["content"])
    content["items"] = [line for line in content["items"] if line["key"] != "supplies"]
    if mode.startswith("edit"):
        if mode == "edit_empty":
            content["items"].append(dict(key="supplies", label="준비물", value=" ", source=dict(type="teacher_input")))
        response = client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json=dict(content=content))
        assert response.status_code == (422 if mode == "edit_empty" else 200), response.text
    if mode == "regenerate":
        assert client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    confirm_all(client, teacher, note_list(client, teacher).json()["items"])
    if mode == "send_missing":
        if note_backend == "mock":
            store.state().notes[UUID(target["id"])].content = content
        else:
            with transaction() as conn:
                conn.execute(text("UPDATE daily_notes SET content=CAST(:content AS jsonb) WHERE id=:id"),
                             dict(id=target["id"], content=json.dumps(content)))
    sent = client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200, sent.text
    if mode == "correct_missing":
        current = next(n for n in note_list(client, teacher).json()["items"] if n["id"] == target["id"])
        corrected = client.post(f"{BASE}/daily-notes/{target['id']}/correct", headers=teacher,
            json=dict(content=content, version=current["version"], reason_text="[TEST] 하루 정정"))
        assert corrected.status_code == 200, corrected.text
    parent_note = next(n for n in client.get(BASE + "/daily-notes", headers=parent,
        params={"date": batch()["note_date"]}).json()["items"] if n["id"] == target["id"])
    assert next(line["value"] for line in parent_note["content"]["items"] if line["key"] == "supplies") == sentence


def test_blank_supplies_adds_nothing_without_outside_ai(client, teacher, director, note_backend, monkeypatch):  # noqa: F811
    """비워 두면 AI가 통신문을 읽어 채워요. 바깥 AI를 쓰지 않는 환경은 통신문 글을 잘라 넣지 않고 줄을 비워 둬요."""
    from dataclasses import replace
    from datetime import datetime
    from app.core import config
    from app.core.schedule import KST
    from app.modules.daily_notes.review import next_attendance
    from tests.integration.api.test_resources import upload
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    following = next_attendance(datetime.now(KST).date())
    body = f"## 행사 준비\n{following.month}/{following.day} 공방 — [TEST] 개인 물통"
    assert upload(client, director, content=body.encode()).status_code == 202
    assert draft(client, teacher, supplies="").status_code == 202
    notes = note_list(client, teacher).json()["items"]
    assert notes
    for note in notes:
        assert not any(line["key"] == "supplies" for line in note["content"]["items"])
        assert "공방" not in str(note["content"])
