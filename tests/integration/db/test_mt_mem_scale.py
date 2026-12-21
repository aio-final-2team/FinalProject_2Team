"""[TEST] 격리 DB에서 A 알림장·회신의 실제 작성 입력을 측정한다. 출력에는 집계만 남긴다."""

import json
import os
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from agents.graphs import daily_note
from app.core.constants import CARE_NOTE_CATEGORIES, REJECTION_REASON_LABELS
from app.mock import seed
from app.modules.daily_notes import runner
from app.modules.documents import reply_service as reply
from app.modules.memories import memories
from app.modules.orchestration.interfaces import Incident, WorkItem
from tests.integration.db.test_a_reply import QUOTE, start
from tests.integration.db.test_a_sources import EVENT, ORG, PARENT, STAFF, upload

MARKER = "[TEST] 가상기억"
MESSAGE = f"{MARKER} {EVENT} 준비물을 안내해 주세요. " * 2


def grow(conn, rid, previous, size):
    """종류별 누적 N행. 한 사유에 활성 규칙 하나라 기존 사유 외에는 시험용 고유 코드를 쓴다."""
    params = dict(org=ORG, child=seed.CHILD, teacher=seed.TEACHER, parent=seed.PARENT,
                  lo=previous + 1, hi=size, categories=list(CARE_NOTE_CATEGORIES), codes=list(REJECTION_REASON_LABELS),
                  rid=rid, marker=MARKER, message=MESSAGE)
    conn.execute(pii_json("""
        INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured)
        VALUES (:org,:owner,:child,:kind,:content,CAST(:structured AS jsonb))
    """, writes={'content': 'memories.content', 'structured': 'memories.structured'}), [dict(
        org=ORG, owner=seed.TEACHER if kind == 'tone' else seed.PARENT,
        child=seed.CHILD if kind == 'care_note' else None, kind=kind,
        content=f"{MARKER} {kind} {i:04d}", structured=json.dumps(
            {"category": CARE_NOTE_CATEGORIES[(i-1) % len(CARE_NOTE_CATEGORIES)]} if kind == 'care_note' else {}))
        for i in range(previous + 1, size + 1) for kind in ('tone', 'preference', 'care_note')])
    codes = list(REJECTION_REASON_LABELS)
    conn.execute(pii_json("""
        INSERT INTO memory_rules(org_id,owner_id,reason_code,rule_text,rule_json,status,created_at)
        VALUES (:org,:teacher,:code,:content,CAST(:_pii_rule_json AS jsonb),'active',now()+:position*interval '1 microsecond')
    """, writes={'content': 'memory_rules.rule_text', '_pii_rule_json': 'memory_rules.rule_json'}, defaults={'_pii_rule_json': '{}'}), [dict(
        org=ORG, teacher=seed.TEACHER, code=codes[i-1] if i <= len(codes) else f"test_{i}",
        content=f"{MARKER} 규칙 {i:04d}", position=i) for i in range(previous + 1, size + 1)])
    return conn.scalar(pii_text("""
        WITH added AS (
            INSERT INTO request_messages(org_id, request_id, sender_type, sender_id, body)
            SELECT :org, :rid, 'user', :parent, :message FROM generate_series(greatest(CAST(:lo AS int),2),CAST(:hi AS int))
            RETURNING id
        ) SELECT max(id) FROM added
    """, writes={"message": "request_messages.body"}), params)


class Meter:
    def json(self, system, user):
        elapsed = perf_counter_ns() - self.start
        payload = json.loads(user)
        prompt = system + user
        refs = payload["memories"]
        counts = dict(tones=sum(m["kind"] == "tone" for m in refs), rules=sum(m["kind"] == "rule" for m in refs),
                      preferences=len(payload.get("preferences", [])), dialogue=len(payload.get("question", "")),
                      care=len(payload.get("care_notes", payload.get("child_notes", []))))
        self.samples.append(dict(chars=len(prompt), tokens=(len(prompt.encode()) + 2) // 3, **counts))
        self.timings.append(elapsed)
        if "question" in payload:
            assert payload["question"].endswith(MESSAGE)
            return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=payload["chunks"][0]["chunk_id"], quote=QUOTE)])
        return {"child": "놀이를 했어요."}

    def measure(self, run):
        self.samples, self.timings = [], []
        for _ in range(4):  # 첫 실행을 빼고 3회 중앙값
            self.start = perf_counter_ns()
            run()
        assert len(self.samples) == 4 and all(row == self.samples[0] for row in self.samples)
        return dict(self.samples[0], ms=round(median(self.timings[1:]) / 1e6, 3))


def note_entry():
    return dict(id="[TEST]", org_id=ORG, classroom_id=STAFF.classroom_id, author_id=seed.TEACHER,
                note_date=STAFF.today, target=STAFF, child_memos=[dict(child_id=str(seed.CHILD), memo="놀이")],
                activities="[TEST] 놀이", supplies="")


def measure_scale(engine, monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL", "")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    meter = Meter()

    def respond(model, system, user):
        return dict(passed=True, issues=[]) if model.role == "CHECKER" else meter.json(system, user)

    monkeypatch.setattr(reply._Model, "json", respond)
    upload(f"{EVENT} {QUOTE}")
    with engine.begin() as conn:
        rid = start(conn, body=MESSAGE)
        source, = reply.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)

    def note():
        with engine.connect() as conn:
            payload = runner._payload(conn, note_entry())
        child = next(c for c in payload["children"] if c["child_id"] == str(seed.CHILD))
        daily_note.write(meter, payload, child, [])

    rows, previous = [], 0
    for size in (10, 100, 1000):
        with engine.begin() as conn:
            version = grow(conn, rid, previous, size)
            rules = memories.active_rules(conn, ORG, seed.TEACHER, prompt_limits=True)
            assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid"), dict(rid=rid)) == size
        event = Incident(ORG, rid, "request", rid, version, "inquiry", replace(PARENT, teacher_id=seed.TEACHER), "[TEST]")
        inquiry = meter.measure(lambda: reply.draft_answer(event, WorkItem(1, "inquiry"), [source]))
        rows.append(dict(n=size, active=len(rules), note=meter.measure(note), inquiry=inquiry))
        previous = size
    assert MARKER not in json.dumps(rows, ensure_ascii=False)
    with engine.connect() as conn:
        for table in ("events", "ai_runs"):
            assert MARKER not in str(conn.scalars(text(f"SELECT to_jsonb(log_row) FROM {table} log_row")).all())
    return rows


def test_memory_scale(seeded_db, monkeypatch):
    if os.getenv("MT_MEM_BASELINE"):
        # 같은 자료·실제 작성기에서 상한만 꺼서 출발판 입력 길이를 재현해요.
        def unbounded(read):
            def load(*args, **kwargs):
                return read(*args, **(kwargs | {"prompt_limits": False}))
            return load

        for name in ("load_child_notes", "active_rules"):
            monkeypatch.setattr(memories, name, unbounded(getattr(memories, name)))
        monkeypatch.setattr(reply, "dialogue_window", lambda body: (0, body))
    rows = measure_scale(seeded_db, monkeypatch)
    if destination := os.getenv("MT_MEM_SCALE_OUTPUT"):
        Path(destination).write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    for row in rows:
        print(json.dumps(row))
        assert row["note"]["tones"] == row["inquiry"]["tones"] == 8
        assert row["inquiry"]["preferences"] == 5
        assert row["inquiry"]["rules"] == 6
        assert row["note"]["care"] == row["inquiry"]["care"] > 0
    if not os.getenv("MT_MEM_BASELINE"):
        assert rows[1]["note"]["chars"] == rows[2]["note"]["chars"]
        assert rows[1]["inquiry"]["chars"] == rows[2]["inquiry"]["chars"]
