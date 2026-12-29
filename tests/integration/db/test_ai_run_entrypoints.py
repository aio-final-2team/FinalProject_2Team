"""[TEST] 합성 자료·가짜 SDK로 업무 입구부터 실제 ai_runs 저장까지 확인해요."""

import json
from dataclasses import replace
from datetime import datetime
from io import BytesIO
from threading import current_thread
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import text

from agents import llm, page_read
from app.core import ai_runs, config, db, media, users
from app.core.schedule import KST
from app.maintenance import classify_care_notes, menu_book
from app.mock import seed
from app.modules.documents import answer, audience, ingest, menu_jobs, menu_questions
from app.modules.memories import memories
from app.modules.orchestration.entry import run_dispatch
from app.modules.requests.audit import request_run

DAY = datetime.now(KST).date()  # 지난 날짜의 식단은 묻지 않아서 오늘로 둬요
BODY = f"- [TEST] 눈꽃놀이: {DAY}"


@pytest.fixture
def fake_ai(monkeypatch, tmp_path):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LLM_MODEL_DEFAULT", "test-entry-model")
    monkeypatch.setenv("LLM_MODEL_MEMORY", "test-entry-model")
    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(config, "settings", replace(config.settings, event_page_images=True))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    calls = []

    def create(**kwargs):
        assert not db.holding()
        value = kwargs["messages"][1]["content"]
        data = json.loads(value[0]["text"] if isinstance(value, list) else value)
        calls.append((current_thread().name, data))
        if "before" in data or "line" in data:
            result = dict(text=BODY)
        elif "chunks" in data:
            result = dict(items=[])
        elif "new" in data:
            result = dict(conflicts=[], same=[], answers=[dict(pair, same=True) for pair in data.get("questions", [])])
        elif "care_note" in data:
            result = dict(category="알레르기", items=["치즈"])
        elif "parent_body" in data:
            result = dict(candidates=[])
        elif "item" in data and "names" in data:
            result = dict(names=["우유"], beyond=False)
        elif "items" in data and "foods" in data:
            result = dict(foods=[dict(food=food["food"], items=data["items"]) for food in data["foods"]])
        elif "item" in data and "foods" in data:
            result = dict(picks=[0])
        elif "lines" in data:
            result = dict(kinds=["event"], rows=[], legend=[], periods=[], other_dates=[],
                          events=[dict(id=1, name="[TEST] 눈꽃놀이", name_line=1, kind="event",
                                       first=str(DAY), when=str(DAY), when_line=1)],
                          event_dates=[dict(ref=n, id=1) for n, line, _ in data["date_refs"] if line == 1],
                          not_dates=[n for n, line, _ in data["date_refs"] if line != 1])
        else:
            result = {}
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=11, completion_tokens=3),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

    monkeypatch.setattr("openai.OpenAI", lambda **kw: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))))

    def probabilities(images, questions):
        # 쪽 읽기와 줄 확대의 두 겹 스레드 모두 실제 기록 문맥을 이어받아야 해요.
        with llm.model_call("test-jev", "DOCUMENT"):
            if "diff" in questions:
                return {"diff": .4, "0": .4}
            return {key: dict(top=0, bottom=1, left=0, right=1) if str(key).startswith("box") else .9
                    for key in questions}

    monkeypatch.setattr(page_read.jev, "probabilities", probabilities)
    return calls


def upload(data, filename="[TEST].txt"):
    row, created = ingest.upload(users.get_user(seed.DIRECTOR), filename, data, "notice", "all", [], DAY, None)
    assert created and row["ingest_status"] == "succeeded", row
    return row["id"]


def finish(engine, doc):
    with engine.connect() as conn:
        jobs = conn.scalars(text("SELECT id FROM agent_dispatch WHERE source_id=:doc ORDER BY created_at"),
                            dict(doc=str(doc))).all()
    for job in jobs:
        run_dispatch(job)
    with engine.connect() as conn:
        states = conn.scalars(text("SELECT status FROM agent_dispatch WHERE source_id=:doc"), dict(doc=str(doc))).all()
    assert states == ["done"] * 3


def rows(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()


def test_upload_threads_schedule_compare_audience_and_inner_request(seeded_db, fake_ai):
    old = upload(BODY.encode())
    finish(seeded_db, old)
    picture = BytesIO()
    Image.new("RGB", (40, 40), "white").save(picture, "PNG")
    doc = upload(picture.getvalue(), "[TEST].png")
    finish(seeded_db, doc)
    audience.suggest(users.get_user(seed.DIRECTOR), doc, model=llm.OpenAIModel("DOCUMENT"))
    found = rows(seeded_db)
    own = [r for r in found if r.target_id == str(doc)]
    assert {r.feature for r in own} == {
        "document_read", "document_menu", "document_events", "document_compare", "document_audience"}
    assert all(r.feature != "unknown" and r.org_id == seed.ORG and r.target_type == "document" for r in found)
    assert all(r.target_id in {str(old), str(doc)} for r in found)
    assert all(r.prompt_version for r in found if r.model != "test-jev")
    assert len([r for r in own if r.feature == "document_read"]) == 5
    assert len({name for name, data in fake_ai if "before" in data or "line" in data}) == 2
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT title,date,status FROM org_events WHERE document_id=:doc"),
                            dict(doc=doc)).one() == ("[TEST] 눈꽃놀이", DAY, "pending")
    target = uuid4()
    with ai_runs.ai_run("document_read", "reader", org_id=seed.ORG, target_type="document", target_id=doc):
        with request_run(dict(id=target, org_id=seed.ORG, child_id=seed.CHILD), "checker"):
            ai_runs.record(model="test-inner")
        ai_runs.record(model="test-restored")
    inner, outer = rows(seeded_db)[-2:]
    assert (inner.feature, inner.role, inner.target_type, inner.target_id) == ("request", "checker", "request", str(target))
    assert (outer.feature, outer.target_type, outer.target_id, outer.child_id) == ("document_read", "document", str(doc), None)


@pytest.mark.parametrize("broken_log", [False, True])
def test_reread_command_finishes_even_when_record_fails(seeded_db, fake_ai, monkeypatch, caplog, broken_log):
    doc = upload(BODY.encode())
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM agent_dispatch WHERE source_id=:doc"), dict(doc=str(doc)))
    if broken_log:
        def fail(*args):
            raise RuntimeError("[TEST] 기록 unavailable")
        monkeypatch.setattr(ai_runs, "write", fail)
    result = menu_book.backfill(seed.ORG, doc, apply=True, stage="all")
    assert result["empty"] == 1 and result["events"][str(seed.ORG)]["done"] == 1
    finish(seeded_db, doc)
    found = rows(seeded_db)
    if broken_log:
        assert not found and "step=record" in caplog.text
    else:
        assert {r.feature for r in found} == {"document_menu", "document_events", "document_compare"}
        assert all(r.org_id == seed.ORG and r.target_type == "document" and r.target_id == str(doc) for r in found)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM org_events WHERE document_id=:doc AND status='pending'"), dict(doc=doc)) == 1


def test_memory_batch_and_request_learning_keep_owner_and_target(seeded_db, fake_ai):
    with seeded_db.begin() as conn:
        mid = conn.scalar(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
            VALUES (:org,:owner,:child,'care_note','[TEST] 치즈 알레르기가 있어요.','{}','confirmed') RETURNING id"""),
            dict(org=seed.ORG, owner=seed.PARENT, child=seed.CHILD))
        rid = conn.scalar(text("""UPDATE requests SET status='completed',requester_id=:owner,child_id=:child
            WHERE id=:id RETURNING id"""), dict(id=seed.DEMO_NOTE_REQUESTS[0]["id"], owner=seed.PARENT, child=seed.CHILD))
    assert rid
    assert classify_care_notes.run(apply=True) == dict(target=1, updated=1, unknown=0, skipped=0, failed=0)
    memories.after_request(rid)
    batch, learned = rows(seeded_db)
    assert all(r.feature == "memory" and r.org_id == seed.ORG and r.child_id == seed.CHILD for r in (batch, learned))
    assert (batch.role, batch.target_type, batch.target_id) == ("classifier", "memory", str(mid))
    assert (learned.role, learned.target_type, learned.target_id) == ("extractor", "request", str(rid))
    doc = upload(BODY.encode())
    with seeded_db.begin() as conn:
        menu_jobs.insert(conn, seed.ORG, doc, [dict(day=DAY, meal="점심", status="pending", legend={},
            dishes=[dict(name="치즈빵", marks="①", numbers=[1])], evidence={"lines": []})])
    menu_questions.refresh(seed.ORG)  # 주기 점검도 업로드와 같은 입구를 써요.
    checks = rows(seeded_db)[2:]
    shared = [r for r in checks if r.target_type == "organization"]
    suggested = [r for r in checks if r.target_type == "document"]
    assert len(shared) == 5 and all(r.target_id == str(seed.ORG) for r in shared)
    assert len(suggested) == 1 and suggested[0].target_id == str(doc)
    assert all(r.feature == "document_menu" and r.role == "checker" and r.org_id == seed.ORG for r in checks)
    menu_questions.refresh(seed.ORG)
    assert len(rows(seeded_db)) == 8
