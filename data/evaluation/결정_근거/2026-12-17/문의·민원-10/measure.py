"""[TEST] 공용 시험 DB에서 기존 요청 실행기의 제한·재전달을 가상 시각으로 비교해요."""
import hashlib
import json
import os
import subprocess
import time
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from app.core import jobs, users
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import agent_stub, commands, graph_agent, runner


DELAYS = [30, 60, 89, 90, 91, 120, 150, 179, 180, 181, 210, 240, 270, 299, 300,
          301, 330, 360, 390, 420, 450, 480, 510, 540, 570, 600, 630, 660, 690, 720]
LIMITS = (90, 180, 300)


class ScheduledFuture:
    """실제 대기 대신 완료 예정 시각을 지정해요. 저장과 인계는 제품 코드를 써요."""
    def __init__(self, rid, duration, failing):
        self.rid, self.duration, self.failing = rid, duration, failing
        self.finished = False
        self.timeout = None

    def result(self, timeout):
        self.timeout = timeout
        if self.duration > timeout:
            raise TimeoutError("[TEST] 예정 시각이 대기 한도를 넘어요")
        self.finished = True
        if self.failing:
            raise RuntimeError("[TEST] 모델 대역 실패")
        agent_stub.run_request(self.rid)

    def done(self):
        return self.finished

    def exception(self):
        return RuntimeError("[TEST] 모델 대역 실패") if self.failing else None


def intake(engine, parent, suffix):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, parent, type="inquiry", child_id=seed.CHILD,
                                body="[TEST] 내일 준비물을 알려 주세요. " + suffix,
                                client_request_id=str(uuid4()), trace_id="[TEST]",
                                design="legacy")
        return req["id"]


def snapshot(engine, rid):
    with engine.connect() as conn:
        cards = list(conn.execute(text(
            "SELECT id,kind,status,version,draft,check_result,assignee_id FROM cards WHERE request_id=:id"),
            dict(id=rid)).mappings())
        events = list(conn.execute(text(
            "SELECT action,detail,created_at FROM events WHERE request_id=:id ORDER BY id"),
            dict(id=rid)).mappings())
        status = conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid))
    return dict(status=status, cards=[dict(c) for c in cards], events=[dict(e) for e in events])


def aggregate(rows):
    result = []
    for repeat in (1, 2, 3):
        for limit in LIMITS:
            for group in ("delay", "failure"):
                sample = [r for r in rows if (r["repeat"], r["limit"], r["group"]) == (repeat, limit, group)]
                result.append(dict(repeat=repeat, limit=limit, group=group, cases=len(sample),
                                   completed=sum(r["has_draft"] for r in sample),
                                   unnecessary_handoff=sum(r["unnecessary_handoff"] for r in sample),
                                   missing=sum(r["missing"] for r in sample),
                                   extra_cards=sum(max(0, len(r["snapshot"]["cards"]) - 1) for r in sample),
                                   reasons=dict(Counter(r["reason"] or "completed" for r in sample))))
    return result


def test_measure(seeded_db, monkeypatch):
    start = time.monotonic()
    engine = seeded_db
    assert engine.url.host in ("localhost", "127.0.0.1") and engine.url.port == 55433
    assert engine.url.database.startswith("t_")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    assert commit.startswith("ad2958df")
    for name in list(os.environ):
        if name.startswith("LLM_MODEL_") or name in ("OPENAI_API_KEY", "EMBEDDING_MODEL", "REQUEST_COLLAB_GRAPH"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(runner, "settings", replace(runner.settings, run_in="worker"))
    # A 배정 및 승인 그래프 복구는 별도 줄의 대상이에요. 기존 요청의 점검만 실행해요.
    monkeypatch.setattr(entry, "sweep", lambda *_: 0)
    monkeypatch.setattr(graph_agent, "sweep_approval_resumes", lambda: None)
    parent = users.get_user(seed.PARENT)
    cases = []
    for repeat in (1, 2, 3):
        for limit in LIMITS:
            monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", limit)
            for group in ("delay", "failure"):
                for index, duration in enumerate(DELAYS if group == "delay" else range(1, 31)):
                    rid = intake(engine, parent, f"{repeat}-{limit}-{group}-{index}")
                    future = ScheduledFuture(rid, duration, group == "failure")
                    monkeypatch.setattr(runner, "_start_agent", lambda _rid, f=future: f)
                    runner.run_request(rid)
                    snap = snapshot(engine, rid)
                    assert future.timeout == limit
                    reason = next((e["detail"]["handoff_reason"] for e in snap["events"]
                                   if e["detail"].get("handoff_reason")), None)
                    expected = "ai_failed" if group == "failure" else ("ai_timeout" if duration > limit else None)
                    assert reason == expected
                    assert len(snap["cards"]) == 1 and snap["status"] == "awaiting_review"
                    card = snap["cards"][0]
                    assert card["assignee_id"] == seed.TEACHER and card["kind"] == "reply_draft"
                    has_draft = bool(card["draft"].get("text"))
                    assert has_draft == (expected is None)
                    if expected:
                        assert card["check_result"]["issues"][0]["problem"] == runner.HANDOFF_FACTS[expected]
                    cases.append(dict(repeat=repeat, limit=limit, group=group, index=index,
                                      duration=duration, request_id=rid, reason=reason,
                                      observed_wait=min(duration, limit), has_draft=has_draft,
                                      unnecessary_handoff=group == "delay" and reason == "ai_timeout",
                                      missing=not snap["cards"], snapshot=snap))
            print(f"[TEST] repeat={repeat} limit={limit} cases={len(cases)}", flush=True)

    sweep_cases = []
    for repeat in (1, 2, 3):
        ids = [intake(engine, parent, f"queue-{repeat}-{i}") for i in range(30)]
        now = datetime.now(timezone.utc)
        with engine.begin() as conn:
            for rid in ids:
                conn.execute(text("UPDATE requests SET created_at=:at WHERE id=:id"), dict(id=rid, at=now))
        published = []
        monkeypatch.setattr(jobs, "publish", lambda job, rid: published.append((job, rid)))
        timeline = []
        # 첫 경계는 엄격한 초과이고 재전달 뒤 경계는 이상이에요.
        for elapsed in (299.999, 300, 300.001, 600, 600.001, 900):
            at = now + timedelta(seconds=elapsed)
            runner.sweep_missing_cards(at)
            timeline.append(dict(elapsed=elapsed, snapshots={str(rid): snapshot(engine, rid) for rid in ids}))
        for rid in ids:
            states = [t["snapshots"][str(rid)] for t in timeline]
            requeues = [sum(e["action"] == "agent_requeued" for e in s["events"]) for s in states]
            card_counts = [len(s["cards"]) for s in states]
            assert requeues == [0, 0, 1, 1, 1, 1]
            assert card_counts == [0, 0, 0, 0, 1, 1]
            assert published.count(("request", rid)) == 1
            assert states[-1]["cards"][0]["draft"] == {}
            assert states[-1]["status"] == "awaiting_review"
            sweep_cases.append(dict(repeat=repeat, request_id=rid, requeues=requeues,
                                    card_counts=card_counts, publications=published.count(("request", rid)),
                                    timeline=[dict(elapsed=t["elapsed"], snapshot=t["snapshots"][str(rid)])
                                              for t in timeline]))
    result = dict(commit=commit, clock="scheduled_future_and_injected_sweep_now",
                  delay_seconds=DELAYS, failure_seconds=list(range(1, 31)), limits=LIMITS,
                  external_model_calls=0, cases=cases, summary=aggregate(cases), sweep_cases=sweep_cases,
                  wall_seconds=round(time.monotonic() - start, 3),
                  source_sha256={name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in (
                      "apps/api/app/modules/requests/runner.py", "apps/api/app/modules/requests/agent_stub.py")})
    folder = Path(os.environ.get("LEDGER_OUTPUT", Path(__file__).resolve().parent))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
    assert len(cases) == 540 and len(sweep_cases) == 90
    print("[TEST] measured 540 timeout cases and 90 queue-loss cases", flush=True)
