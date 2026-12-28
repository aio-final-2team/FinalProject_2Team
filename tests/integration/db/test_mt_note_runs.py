"""[TEST] 실제 그래프와 활동 제안 스레드에서 대역 SDK를 거쳐 저장한 호출을 확인한다."""

import json
from dataclasses import replace
from threading import Barrier

import pytest
from sqlalchemy import event, text

from agents import llm
from app.core import config, media, note_activities, users
from app.core.request_id import active_trace_id
from app.mock import seed
from app.modules.daily_notes import audit, notes, runner
from app.modules.photos import class_photos
from tests.integration.db.test_daily_notes_runner import draft, teacher as teacher
from tests.integration.db.test_mt_base_calls import INPUT, OUTPUT, PRIVATE_ERROR, records, response, sdk as sdk
from tests.integration.db.test_pr2fix_b import DAY, OTHER, analyze, upload


@pytest.fixture(params=[("legacy", "basic"), ("a", "debug")])
def level(request, monkeypatch):
    design, detail = request.param
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=detail))
    return detail


def test_actions_without_schema_probe(db_client, teacher, seeded_db):
    key = draft(db_client, teacher, activities=INPUT, supplies="").json()["input_id"]
    with seeded_db.connect() as conn:
        row = conn.execute(text("SELECT * FROM daily_notes WHERE input_id=:id LIMIT 1"), {"id": key}).mappings().one()
        old = dict(row, open_checks=[dict(id="1", item_key="day", kind="sensitive", sentence=INPUT)])
        queries = []
        event.listen(conn, "before_cursor_execute", lambda c, cursor, stmt, *args: queries.append(stmt))
        audit.regenerated(conn, old, row, json.dumps({"items": [INPUT]}), "auto_retry")
        audit.resolved(conn, old, row, seed.TEACHER, ["1"])
        rows = conn.execute(text("""SELECT action,detail FROM events WHERE daily_note_id=:id
            AND action<>'daily_note_drafted' ORDER BY id"""), {"id": row.id}).all()
        assert INPUT not in str(rows) and all("event" not in r.detail for r in rows)
        assert [r.action for r in rows] == ["daily_note_regenerated", "daily_note_check_resolved"]
        assert not any("pg_constraint" in q for q in queries)


@pytest.fixture
def open_days(monkeypatch):
    """주말이나 쉬는 날 앞에 돌려도 쉬는 날 다시 묻기가 호출 수에 섞이지 않게 해요."""
    monkeypatch.setattr("agents.graphs.daily_note.closed_ahead", lambda *_, **__: [])


def test_graph_attempts_by_child(level, db_client, teacher, seeded_db, monkeypatch, sdk, open_days):
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))
    monkeypatch.setenv("NOTE_DRAFT_CONCURRENCY", "2")
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    gate = Barrier(2, timeout=10)
    retried = checked = False

    def call(model, system, user):
        nonlocal retried, checked
        value = json.loads(user)
        if "documents" in value:  # 비운 준비물을 통신문에서 찾는 호출
            return response('{"items": []}')
        first = value["child_memo"] == INPUT
        if model.role == "DOCUMENT":
            if first and not retried:
                retried = True
                model.sleep = lambda _: None
                raise TimeoutError(PRIVATE_ERROR)
            if not value["review_issues"]:
                gate.wait()
            answer = {"child": value["child_memo"]}
        elif not first:
            answer = {"checks": [], "safety_omissions": ["원문", {"kind": INPUT}]}
        elif not checked:
            checked = True
            issue = dict(kind="not_in_memo", problem=OUTPUT, sentence=INPUT)
            answer = {"checks": [issue, issue], "safety_omissions": ["medication", "allergy", "accident", "allergy"]}
        else:
            answer = {"checks": [], "safety_omissions": []}
        return response(json.dumps(answer, ensure_ascii=False))

    monkeypatch.setattr(llm.OpenAIModel, "_call", call)
    result = draft(db_client, dict(teacher, **{"X-Request-ID": "test-draft"}), supplies="",
                   child_memos=[dict(child_id=str(k), memo=m) for k, m in [(seed.CHILD, INPUT), (OTHER, OUTPUT)]])
    assert result.status_code == 202
    with seeded_db.connect() as conn:
        ids = dict(conn.execute(text("SELECT child_id,id::text FROM daily_notes WHERE input_id=:id"),
                                {"id": result.json()["input_id"]}).all())
    rows = records(seeded_db)
    shared, rows = [r for r in rows if r.child_id is None], [r for r in rows if r.child_id]
    assert [r.role for r in shared] == (["writer"] if level == "debug" else [])  # A는 비운 준비물을 반에서 한 번 찾는다
    assert len(ids) == 20 and len(rows) == 6
    for row in rows:
        assert (row.feature, row.org_id, row.trace_id) == ("daily_note", seed.ORG, "test-draft")
        assert (row.target_type, row.target_id) == ("note", ids[row.child_id])
        assert row.prompt_version and row.outcome == "ok" and row.latency_ms >= 0
        assert (row.prompt_tokens, row.completion_tokens) == (91, 7)
    w1, c1, w2, c2 = [r for r in rows if r.child_id == seed.CHILD]
    other_w, other_c = [r for r in rows if r.child_id == OTHER]
    assert [r.role for r in (w1, c1, w2, c2, other_w, other_c)] == ["writer", "checker"] * 3
    assert w1.retries == 1 and w1.error_type == "TimeoutError"
    assert c1.check_issue_codes == dict(not_in_memo=2, medication_omitted=1, allergy_omitted=2, accident_omitted=1)
    assert other_c.check_issue_codes == {"safety_unassessed": 1}
    assert all(r.check_issue_codes == {} for r in (w1, w2, other_w, c2))
    if level == "debug":
        assert c1.detail["attempts"][0].count("not_in_memo") == 2
        assert c2.detail == {"attempts": [[]]}
    else:
        assert all(r.detail is None for r in rows)


def test_activity_context(level, seeded_db, monkeypatch, sdk, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    staff = users.get_user(seed.TEACHER)
    pid = upload(staff)
    analyze(monkeypatch, staff, pid)
    class_photos.confirm_no_children(staff, pid, True)
    body = note_activities.ActivitySuggestIn(note_date=DAY, photo_ids=[pid], teacher_text=INPUT)
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    suggestion = dict(title=OUTPUT, text=OUTPUT, photo_ids=[str(pid)], cover_photo_id=str(pid),
                      sources=["photo"], confirmed=False)
    sdk.chat.completions.create.return_value = response(json.dumps({"activities": [suggestion]}, ensure_ascii=False))
    token = active_trace_id.set("test-photo")
    try:
        assert notes.suggest_activities(staff, seed.CLASS_STAR, body).activities
    finally:
        active_trace_id.reset(token)
    row, = records(seeded_db)
    assert (row.feature, row.role, row.trace_id) == ("photo_activity", "suggest", "test-photo")
    assert (row.target_type, row.target_id, row.org_id) == ("classroom", str(seed.CLASS_STAR), seed.ORG)
    assert row.child_id is None and row.prompt_tokens == 91
    with seeded_db.connect() as conn:
        detail = conn.scalar(text("SELECT detail FROM events WHERE action='note_activities_suggested'"))
    assert INPUT not in str(detail) and OUTPUT not in str(detail)
    assert detail["photo_count"] == 1 and detail["trace_id"] == row.trace_id
    assert detail["elapsed_ms"] >= row.latency_ms and "manual_switch" not in detail


def test_malformed_check_and_link_failure_keep_the_note(db_client, teacher, seeded_db, monkeypatch, sdk, caplog, open_days):
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer="graph"))
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    sdk.chat.completions.create.side_effect = [
        response(json.dumps({"child": INPUT})), response(OUTPUT), response('{"checks":[]}')
    ]
    with seeded_db.begin() as conn:
        conn.execute(text("ALTER TABLE ai_runs ADD CONSTRAINT test_link CHECK (target_id LIKE 'draft:%')"))
    try:
        result = draft(db_client, teacher, supplies="", child_memos=[dict(child_id=str(seed.CHILD), memo=INPUT)])
        with seeded_db.connect() as conn:
            assert conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"),
                               dict(id=result.json()["input_id"])) == "succeeded"
            assert INPUT in str(conn.scalar(text("SELECT content FROM daily_notes WHERE child_id=:id"),
                                            dict(id=seed.CHILD)))
        writer, malformed, ok = records(seeded_db)
        assert [r.role for r in (writer, malformed, ok)] == ["writer", "checker", "checker"]
        assert malformed.outcome == "failed" and malformed.check_issue_codes == {"check_failed": 1}
        assert ok.outcome == "ok" and ok.check_issue_codes == {"safety_unassessed": 1}
        assert "step=link" in caplog.text and INPUT not in caplog.text and OUTPUT not in caplog.text
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text("ALTER TABLE ai_runs DROP CONSTRAINT test_link"))
