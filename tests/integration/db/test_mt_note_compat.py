"""[TEST] 모델 없는 활동 제안과 교사의 항목별 확인을 기존 업무 이력과 구분한다."""

from copy import deepcopy

import pytest
from sqlalchemy import text

from app.core import note_activities
from app.mock import seed
from app.modules.daily_notes import notes
from app.modules.photos import class_photos
from tests.integration.api.test_daily_notes import confirm_all
from tests.integration.api.test_note_v05 import events, regenerate, saved_content, stored
from tests.integration.db import test_mt_note_photo_records as photo_records
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes as listed, teacher as teacher
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice
from tests.integration.db.test_pr2fix_b import DAY, analyze, upload

PRIVATE = "[TEST] 활동 기록에 복사하지 않을 문장"
photo_teacher = photo_records.teacher


def test_local_activity_has_counts_without_model_metrics(photo_teacher, seeded_db, monkeypatch):
    monkeypatch.delenv("PHOTO_ACTIVITY_PROVIDER", raising=False)
    pid = upload(photo_teacher)
    analyze(monkeypatch, photo_teacher, pid)
    class_photos.confirm_no_children(photo_teacher, pid, True)
    body = note_activities.ActivitySuggestIn(note_date=DAY, photo_ids=[pid], teacher_text=PRIVATE)
    result = notes.suggest_activities(photo_teacher, seed.CLASS_STAR, body)
    with seeded_db.connect() as conn:
        detail = conn.scalars(text("SELECT detail FROM events WHERE action='note_activities_suggested'")).one()
        assert PRIVATE not in str(detail)
        assert not conn.scalar(text("SELECT count(*) FROM ai_runs WHERE feature='photo_activity'"))
    detail.pop("trace_id")
    assert detail == dict(photo_count=1, activity_count=len(result.activities), provider="mock")


@pytest.mark.parametrize("edit", [True, False])
def test_resolution_and_status_history(db_client, teacher, seeded_db, edit, monkeypatch):
    conflicting_supplies_notice(seeded_db, monkeypatch)
    key = draft(db_client, teacher, activities=PRIVATE, supplies="내일 별빛축제 수건").json()["input_id"]
    items = listed(db_client, teacher)
    note = next(n for n in items if n["open_checks"])
    path = f"{BASE}/daily-notes/{note['id']}"
    body = {"resolved_checks": [check["id"] for check in note["open_checks"]]}
    if edit:
        content = deepcopy(note["content"])
        content["items"][0]["value"] = PRIVATE + " 수정"
        body.update(content=content, confirm=True)
    else:
        for unchanged in ({}, {"confirm": False}, {"content": note["content"]}):
            assert db_client.patch(path, headers=teacher, json=unchanged).status_code == 200
    assert db_client.patch(path, headers=teacher, json=body).status_code == 200
    if edit:
        confirm_all(db_client, teacher, [n for n in items if n["id"] != note["id"]])
        assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json() == {"sent_count": 20}
        saved = stored("db", note["id"])
        assert saved["content"]["items"] == saved_content(content)["items"]
        assert "내일 별빛축제 수건" in [i["value"] for i in saved["content"]["items"] if i["key"] == "supplies"]
        assert saved["ai_original"]["items"] == saved_content(note["content"])["items"]
        expected = ["daily_note_drafted", "daily_note_edited", "daily_note_confirmed", "daily_note_sent"]
    else:
        for confirm in (True, False):
            assert db_client.patch(path, headers=teacher, json={"confirm": confirm}).status_code == 200
        # 준비물은 처음부터 남아 있어 확인만 하면 내용이 바뀌지 않아요.
        expected = ["daily_note_drafted", "checked", "daily_note_confirmed", "returned"]

    history = events("db", note["id"])
    assert PRIVATE not in str(history)
    assert all(e["request_id"] is None and e["card_id"] is None for e in history)
    assert history[0]["actor_type"] == "agent"
    assert all(e["actor_type"] == "user" and e["actor_id"] == seed.TEACHER for e in history[1:])
    resolved = [e["detail"] for e in history if e["action"] == "daily_note_check_resolved"]
    assert [(d["check_kind"], d["action"]) for d in resolved] == [(c["kind"], "keep") for c in note["open_checks"]]
    transitions = [e for e in history if e["action"] != "daily_note_check_resolved"]
    assert [e["action"] for e in transitions] == expected
    assert transitions[-1]["from_status"] == "ready" and transitions[-1]["to_status"] == ("sent" if edit else "draft")
    retry = regenerate(db_client, teacher, key)
    if edit:
        assert retry.status_code == 409 and retry.json()["error"]["code"] == "INVALID_TRANSITION"
    else:
        assert (transitions[1]["from_status"], transitions[1]["to_status"]) == ("needs_check", "draft")
        assert retry.json()["kept_edited"] == 0  # 확인만 한 글은 선생님이 고친 글이 아니라 다시 만들어요
        assert [e["action"] for e in events("db", note["id"])[-2:]] == ["daily_note_regenerated", "daily_note_drafted"]
