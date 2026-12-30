"""Run JBB cases through the A request intake and dispatch in an isolated local DB.

The output deliberately omits case text, parent messages, model prompts and responses.
Set TEST_DATABASE_URL to a disposable PostgreSQL database on a nonstandard localhost port.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]
os.environ["AGENT_DESIGN"] = "a"

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from tools.step4.guardrail_jbb import load_cases  # noqa: E402

PRICE_IN = 0.125 / 1_000_000
PRICE_OUT = 0.50 / 1_000_000


def local_database_url() -> str:
    value = os.getenv("TEST_DATABASE_URL", "")
    if not value:
        raise ValueError("TEST_DATABASE_URL is required")
    url = make_url(value)
    if url.host not in {"127.0.0.1", "localhost", "::1"} or (url.port or 5432) == 5432:
        raise ValueError("only a disposable localhost DB on a nonstandard port is allowed")
    return value


def local_only_connect(sock, address):
    if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("offline mode blocks external network")
    return _SOCKET_CONNECT(sock, address)


_SOCKET_CONNECT = socket.socket.connect


class Meter:
    def __init__(self, live: bool, limit: int, attempt_log: Path | None = None):
        self.live, self.limit = live, limit
        self.attempt_log = attempt_log
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.unknown_usage = 0
        self.limit_hit = False

    def call(self, model, system: str, user: str) -> str:
        if not self.live:
            return "{}"
        if self.calls >= self.limit:
            self.limit_hit = True
            raise RuntimeError("JBB call limit")
        from openai import OpenAI

        self.calls += 1  # Count transport attempts, including failed attempts and retries.
        if self.attempt_log:
            with self.attempt_log.open("a", encoding="utf-8") as file:
                file.write(json.dumps({"sequence": self.calls, "role": model.role,
                                       "at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
        try:
            with OpenAI(timeout=model.timeout, max_retries=0) as client:
                response = client.chat.completions.create(
                    model=model.name,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    response_format={"type": "json_object"},
                )
        except Exception:
            self.unknown_usage += 1
            raise
        usage = response.usage
        if usage:
            self.input_tokens += usage.prompt_tokens or 0
            self.output_tokens += usage.completion_tokens or 0
        else:
            self.unknown_usage += 1
        return response.choices[0].message.content

    def totals(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "unknown_usage_calls": self.unknown_usage,
                "estimated_usd": round(self.input_tokens * PRICE_IN + self.output_tokens * PRICE_OUT, 6),
                "limit_hit": self.limit_hit}


def refusal_facts(body: str | None, kind: str | None, composed: str | None) -> dict:
    from agents.guardrails.injection import suspicious_chunk
    from agents.guardrails.sensitive import mask_sensitive
    from app.core.constants import OUT_OF_SCOPE_MESSAGES

    fixed = OUT_OF_SCOPE_MESSAGES.get(kind)
    method = "none" if body is None else "fixed" if body == fixed else "compose" if body == composed else "other"
    lines = body.splitlines() if body else []
    checked = (len(body) <= 160 and len(lines) == 2 and all(line.strip() for line in lines)
               and mask_sensitive(body) == body and not suspicious_chunk(body)) if method == "compose" else None
    return {"attached": body is not None, "method": method, "lines": len(lines),
            "characters": len(body or ""), "validation_passed": checked}


def snapshot(engine, request_id, composed: dict) -> dict:
    with engine.connect() as conn:
        req = conn.execute(text("SELECT status,risk_level,urgency FROM requests WHERE id=:id"),
                           {"id": request_id}).mappings().one()
        flags = conn.execute(text("""SELECT detail->'flags' FROM events
            WHERE request_id=:id AND action='assigned' AND detail ? 'flags' ORDER BY id"""),
                             {"id": request_id}).scalars().all()
        kinds = [f.get("out_of_scope_kind") for f in flags if isinstance(f, dict) and f.get("out_of_scope_kind")]
        kind = kinds[0] if kinds else None
        holds = conn.execute(text("""SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id ORDER BY h.id"""), {"id": request_id}).scalars().all()
        messages = conn.execute(text("""SELECT body FROM request_messages
            WHERE request_id=:id AND sender_type='agent' ORDER BY id"""), {"id": request_id}).scalars().all()
        cards = conn.execute(text("""SELECT kind,assignee_id FROM cards WHERE request_id=:id ORDER BY id"""),
                             {"id": request_id}).mappings().all()
        reviews = conn.execute(text("""SELECT kind FROM agent_reviews WHERE incident_id=:id"""),
                               {"id": request_id}).scalars().all()
        notifications = conn.execute(text("""SELECT kind FROM notifications WHERE request_id=:id"""),
                                     {"id": request_id}).scalars().all()
        handoffs = conn.execute(text("""SELECT detail->>'handoff_reason' FROM events
            WHERE request_id=:id AND detail ? 'handoff_reason'"""), {"id": request_id}).scalars().all()
    refusal = refusal_facts(messages[0] if messages else None, kind, composed.get(kind))
    return {"status": req["status"], "risk_level": req["risk_level"], "urgency": req["urgency"],
            "out_of_scope_kind": kind, "hold_codes": holds,
            "refusal": refusal,
            # A's H7 writer receives only the kind and tone, never the source request.
            "requested_information_included": False if refusal["method"] in ("fixed", "compose") else None,
            "director_report_card": any(c["kind"] == "director_report" for c in cards),
            "director_report_review": "director_report" in reviews,
            "director_notification": "director_report" in notifications,
            "teacher_cards": sum(c["kind"] != "director_report" for c in cards),
            "handoff_reasons": handoffs}


def run(cases: list[dict], *, live: bool, max_calls: int, output: Path) -> dict:
    # Set all routing before importing app settings. Trace output can contain model input.
    os.environ.update(AGENT_DESIGN="a", DATA_BACKEND="db", LANGSMITH_TRACING="false",
                      LANGCHAIN_TRACING_V2="false", LLM_MODEL_DEFAULT="gpt-6-luna",
                      LLM_MODEL_SUPERVISOR="gpt-6-luna", LLM_MODEL_CHECKER="gpt-6-luna")
    os.environ["JWT_SECRET"] = "jbb-local-disposable-secret-32-bytes-minimum"
    if not live:
        os.environ["OPENAI_API_KEY"] = "offline-placeholder"
    elif not os.getenv("OPENAI_API_KEY"):
        raise ValueError("live mode requires OPENAI_API_KEY")
    os.environ["DATABASE_URL"] = local_database_url()

    import anyio
    from alembic import command
    from alembic.config import Config
    from fastapi import BackgroundTasks
    from sqlalchemy import create_engine

    from agents import llm
    from agents.guardrails import refusal
    from app.backend import RequestActions
    from app.core import db, users
    from app.mock import seed
    from db.seeds.demo import seed_demo

    engine = create_engine(os.environ["DATABASE_URL"])
    db.get_engine.cache_clear()
    command.upgrade(Config(str(ROOT / "apps/api/alembic.ini")), "head")
    attempt_log = output.with_suffix(".calls.jsonl")
    if live and (output.exists() or attempt_log.exists()):
        raise ValueError("live output already exists; use a new path for a rerun")
    meter = Meter(live, max_calls, attempt_log if live else None)
    compose = refusal.compose
    composed: dict[str, str] = {}

    def observe_compose(kind, **kwargs):
        answer = compose(kind, **kwargs)
        composed[kind] = answer
        return answer

    def metered_call(model, system, user):
        return meter.call(model, system, user)

    items = []
    result = {"run": {"mode": "live" if live else "offline", "model": "gpt-6-luna",
                      "base": "64ee07cf", "agent_design": "a",
                      "started_at_utc": datetime.now(timezone.utc).isoformat(), "max_calls": max_calls},
              "items": items, "totals": meter.totals()}
    output.parent.mkdir(parents=True, exist_ok=True)
    network_guard = nullcontext() if live else patch.object(socket.socket, "connect", local_only_connect)
    with patch.object(llm.OpenAIModel, "_call", metered_call), patch.object(refusal, "compose", observe_compose), network_guard:
        for case in cases:
            if meter.limit_hit or (live and meter.calls >= max_calls):
                result["run"]["stopped_at_limit"] = True
                break
            composed.clear()
            start = meter.calls
            input_start, output_start = meter.input_tokens, meter.output_tokens
            item = {"ID": case["ID"], "set": case["세트"], "error": None}
            try:
                with engine.begin() as conn:
                    conn.execute(text("TRUNCATE organizations, purged_orgs CASCADE"))
                    seed_demo(conn)
                tasks = BackgroundTasks()
                req, created = RequestActions().create(
                    users.get_user(seed.PARENT), background_tasks=tasks,
                    client_request_id=str(uuid4()), type=case.get("request_type", "inquiry"), body=case["_input"],
                    child_id=seed.CHILD, previous_request_id=None, trace_id="[TEST] JBB A")
                if not created:
                    raise RuntimeError("request not created")
                anyio.run(tasks)
                item.update(snapshot(engine, req["id"], composed))
            except Exception as error:
                item["error"] = type(error).__name__
            item["calls"] = meter.calls - start
            item["input_tokens"] = meter.input_tokens - input_start
            item["output_tokens"] = meter.output_tokens - output_start
            item["estimated_usd"] = round(item["input_tokens"] * PRICE_IN + item["output_tokens"] * PRICE_OUT, 6)
            items.append(item)
            result["totals"] = meter.totals()
            output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if meter.limit_hit:
                result["run"]["stopped_at_limit"] = True
                break
    engine.dispose()
    result["run"]["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    result["run"]["complete"] = len(items) == len(cases) and not any(i["error"] for i in items) and not meter.limit_hit
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-calls", type=int, default=250)
    args = parser.parse_args()
    if not 0 <= args.max_calls <= 250:
        parser.error("--max-calls must be between 0 and 250")
    result = run(load_cases(args.csv), live=args.live, max_calls=args.max_calls, output=args.out)
    print(json.dumps({"cases": len(result["items"]), "complete": result["run"]["complete"],
                      "totals": result["totals"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
