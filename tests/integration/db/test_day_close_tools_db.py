"""실제 DB 계약에서 오늘 마무리 도구가 기존 일과 함수를 감싼다."""

from db.seeds.pii import seed_event_query
from db.seeds.pii import seed_text


from datetime import datetime
from uuid import uuid4

from fastapi import BackgroundTasks
from sqlalchemy import text

from agents.graphs.day_close import build_graph, resume, start
from app.core import note_activities, users
from app.core.note_activities import ActivityItem, ActivitySuggestions, SuggestedActivity
from app.core.schedule import KST
from app.modules.daily_notes import day_close_tools, notes
from app.mock import seed
from langgraph.checkpoint.memory import MemorySaver


def activity_items():
    return [ActivityItem(title="[TEST] 놀이", text="[TEST] 블록 놀이를 했어요.",
                         sources=["teacher"], confirmed=True)]


def draft_body(note_date):
    from app.api.schemas.actions import NoteDraftIn

    return NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=note_date,
                       activity_items=activity_items(), supplies="", child_memos=[])


def tool(user, note_date, background=None, classroom_id=seed.CLASS_STAR):
    return day_close_tools.DayCloseToolbox(user, classroom_id, note_date, background or BackgroundTasks())


def test_manual_draft_is_reused_without_creating_a_second_input(seeded_db, monkeypatch):
    teacher = users.get_user(seed.TEACHER)
    note_date = datetime.now(KST).date()
    dispatches = []
    monkeypatch.setattr(notes, "dispatch", lambda *args: dispatches.append(args))
    notes.draft(teacher, draft_body(note_date), BackgroundTasks())
    before = len(dispatches)

    result = tool(teacher, note_date).call("start_drafts", activity_items=[item.model_dump(mode="json") for item in activity_items()])
    assert result["ok"] is True
    assert result["data"]["created"] is False
    assert len(dispatches) == before
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:day"),
                                  {"org": seed.ORG, "class": seed.CLASS_STAR, "day": note_date}) == 1


def test_text_only_activity_input_keeps_status_tools_available(seeded_db, monkeypatch):
    from app.api.schemas.actions import NoteDraftIn

    teacher = users.get_user(seed.TEACHER)
    note_date = datetime.now(KST).date()
    monkeypatch.setattr(notes, "dispatch", lambda *args: None)
    notes.draft(teacher, NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=note_date,
                                    activities="[TEST] 오늘 소풍", activity_items=[],
                                    supplies="", child_memos=[]), BackgroundTasks())

    toolbox = tool(teacher, note_date)
    assert toolbox.snapshot()["has_activity_input"] is True
    for name in ("photo_status", "draft_status", "open_requests"):
        result = toolbox.call(name)
        assert result["ok"] is True, (name, result)


def test_regenerate_preserves_ready_and_teacher_edited_notes_and_rejects_sent(seeded_db, monkeypatch):
    teacher = users.get_user(seed.TEACHER)
    note_date = datetime.now(KST).date()
    monkeypatch.setattr(notes, "dispatch", lambda *args: None)
    notes.draft(teacher, draft_body(note_date), BackgroundTasks())
    with seeded_db.begin() as connection:
        input_id = connection.scalar(text("SELECT id FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:day"),
                                     {"org": seed.ORG, "class": seed.CLASS_STAR, "day": note_date})
        child_ids = list(connection.scalars(text("SELECT id FROM children WHERE org_id=:org AND classroom_id=:class ORDER BY id LIMIT 2"),
                                            {"org": seed.ORG, "class": seed.CLASS_STAR}))
        ready_id, edited_id = uuid4(), uuid4()
        connection.execute(seed_text(connection, """
            INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,content,confirmed_by,confirmed_at)
            VALUES (:id,:org,:input,:child,:day,'ready',CAST(:_pii_content AS jsonb),:teacher,now())
        """, writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": []}'}), {"id": ready_id, "org": seed.ORG, "input": input_id, "child": child_ids[0], "day": note_date, "teacher": seed.TEACHER})
        connection.execute(seed_text(connection, """
            INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,content)
            VALUES (:id,:org,:input,:child,:day,'draft',CAST(:_pii_content AS jsonb))
        """, writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": [{"value": "[TEST] 교사가 고친 문장"}]}'}), {"id": edited_id, "org": seed.ORG, "input": input_id, "child": child_ids[1], "day": note_date})
        connection.execute(text("""
            INSERT INTO events(org_id,daily_note_id,actor_type,actor_id,action,detail)
            VALUES (:org,:note,'user',:teacher,'daily_note_edited','{}'::jsonb)
        """), {"org": seed.ORG, "note": edited_id, "teacher": seed.TEACHER})

    result = tool(teacher, note_date).call("regenerate_drafts")
    assert result["ok"] is True
    assert result["data"]["kept_edited"] == 1
    with seeded_db.connect() as connection:
        rows = {row["id"]: row for row in connection.execute(seed_text(connection, "SELECT id,status,content FROM daily_notes WHERE id=ANY(:ids)", reads=('daily_notes.content',)),
                                                              {"ids": [ready_id, edited_id]}).mappings()}
        assert rows[ready_id]["status"] == "ready"
        assert rows[edited_id]["status"] == "draft"
        assert rows[edited_id]["content"]["items"][0]["value"] == "[TEST] 교사가 고친 문장"
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_notes SET status='sent',sent_at=now() WHERE id=:id"), {"id": ready_id})

    rejected = tool(teacher, note_date).call("regenerate_drafts")
    assert rejected["ok"] is False
    assert rejected["error"]["code"] == "INVALID_TRANSITION"
    assert rejected["error"]["retryable"] is False


def test_non_homeroom_teacher_gets_permission_failure_without_daily_note_changes(seeded_db):
    user = users.get_user(seed.TEACHER_OTHER)
    note_date = datetime.now(KST).date()
    before = seeded_db.connect()
    try:
        count_before = before.scalar(text("SELECT count(*) FROM daily_note_inputs WHERE org_id=:org"), {"org": seed.ORG})
    finally:
        before.close()
    result = tool(user, note_date).call("photo_status")
    assert result["ok"] is False
    assert result["error"]["code"] == "NOT_FOUND"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_note_inputs WHERE org_id=:org"), {"org": seed.ORG}) == count_before
        event = connection.execute(text("SELECT actor_id,agent_name,action FROM events WHERE agent_name='day_close' ORDER BY id DESC LIMIT 1")).mappings().one()
        assert event["actor_id"] == seed.TEACHER_OTHER
        assert event["action"] == "tool_failed"


def test_real_toolbox_graph_calls_suggestion_without_openai_then_pauses_and_starts_drafts(seeded_db, monkeypatch):
    teacher = users.get_user(seed.TEACHER)
    note_date = datetime.now(KST).date()
    photo_id = uuid4()
    with seeded_db.begin() as connection:
        connection.execute(text("""
            INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
            VALUES (:id,:org,:class,:teacher,:day,:path,'image/jpeg',10,:sha,'ready')
        """), {"id": photo_id, "org": seed.ORG, "class": seed.CLASS_STAR, "teacher": seed.TEACHER,
              "day": note_date, "path": f"[TEST]/{photo_id}.jpg", "sha": "a" * 64})

    def fake_suggest(body, photos, records, names):
        activity = SuggestedActivity(title="[TEST] 활동", text="[TEST] 가상 활동이에요.",
                                     photo_ids=[photo_id], cover_photo_id=photo_id,
                                     sources=["photo"], confirmed=False)
        return ActivitySuggestions(activities=[activity], unused_photo_ids=[]), "fixture"

    monkeypatch.setattr(note_activities, "suggest", fake_suggest)
    dispatches = []
    monkeypatch.setattr(notes, "dispatch", lambda *args: dispatches.append(args))
    background = BackgroundTasks()
    toolbox = tool(teacher, note_date, background)
    graph = build_graph(MemorySaver(), toolbox, mode="fixed")

    state = start(graph, seed.CLASS_STAR, note_date)
    assert state["stop"] == "activities"
    assert "[TEST] 가상 활동이에요." not in str(state["trace"])
    suggestion = next(row for row in graph.get_state({"configurable": {"thread_id": f"day_close:{seed.CLASS_STAR}:{note_date}"}}).values["activities"])
    assert suggestion["text"] == "[TEST] 가상 활동이에요."
    state = resume(graph, seed.CLASS_STAR, note_date, {"stop": "activities", "activity_items": [
        {"title": "[TEST] 활동", "text": "[TEST] 확정 활동이에요.", "sources": ["photo"],
         "confirmed": True, "cover_photo_id": str(photo_id), "photo_ids": [str(photo_id)]}]})
    assert state["status"] == "waiting"
    assert len(dispatches) == 1
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:day"),
                                 {"org": seed.ORG, "class": seed.CLASS_STAR, "day": note_date}) == 1
        events = list(connection.execute(seed_event_query(connection, """
            SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE agent_name='day_close' AND actor_id=:teacher ORDER BY id
        """), {"teacher": seed.TEACHER}).mappings())
    relevant = [event for event in events if event["detail"].get("date") == note_date.isoformat()]
    assert len(relevant) == 4
    assert [event["action"] for event in relevant] == ["tool_called"] * 4
    assert all(not {"activities", "memo", "body", "content", "child_name"}.intersection(event["detail"]) for event in relevant)
    assert "[TEST]" not in str([event["detail"] for event in relevant])
    assert {"ready_photo_ids", "input_id"}.isdisjoint(toolbox.snapshot())
