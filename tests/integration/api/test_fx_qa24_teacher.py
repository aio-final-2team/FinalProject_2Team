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


@pytest.mark.parametrize("days,conflict", [(1, True), (0, False)])
def test_same_event_different_words_uses_document_date(client, teacher, note_backend, days, conflict):  # noqa: F811
    from datetime import timedelta
    from app.mock import store
    from tests.integration.api.test_resources import upload
    event = store.now().date()
    other = event + timedelta(days=days)
    written = f"{other.month}/{other.day}"
    response = upload(client, teacher, content=(f"{event.month}월 {event.day}일({'월화수목금토일'[event.weekday()]}) "
                                                "현장학습 — 도시락을 챙겨 주세요").encode())
    assert response.status_code == 202, response.text
    supplies = f"현장학습 날 도시락 챙겨 보내 주세요 {written}"
    assert draft(client, teacher, supplies=supplies).status_code == 202
    for note in note_list(client, teacher).json()["items"]:
        checks = [c for c in note["open_checks"] if c["item_key"] == "supplies"]
        assert bool(checks) == conflict
        if conflict:
            from tests.integration.api.helpers import BASE
            updated = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher,
                                   json={"resolved_checks": [c["id"] for c in checks]}).json()["note"]
        else:
            updated = note
        assert next(line["value"] for line in updated["content"]["items"] if line["key"] == "supplies") == supplies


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


def test_blank_supplies_uses_only_next_event_body(client, teacher, note_backend, monkeypatch):  # noqa: F811
    from dataclasses import replace
    from app.core import config
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    from datetime import timedelta
    from app.core.schedule import KST
    from datetime import datetime
    from app.modules.daily_notes.review import next_attendance
    from tests.integration.api.test_resources import upload
    following = next_attendance(datetime.now(KST).date())
    past = following - timedelta(days=10)
    expected = f"{following.month}/{following.day} 공방 — [TEST] 개인 물통"
    body = f"## 1쪽 주요 일정\n{past.month}/{past.day} 지난 상담\n## 2쪽 행사 준비\n{expected}\n## 3쪽 이전 행사\n{past.month}/{past.day} 상담 마감"
    assert upload(client, teacher, content=body.encode()).status_code == 202
    assert draft(client, teacher, supplies="").status_code == 202
    for note in note_list(client, teacher).json()["items"]:
        assert not any(c["item_key"] == "supplies" for c in note["open_checks"])
        body = "\n".join(line["value"] for line in note["content"]["items"] if line["key"] == "supplies")
        assert expected in body and "#" not in body and "상담" not in body
