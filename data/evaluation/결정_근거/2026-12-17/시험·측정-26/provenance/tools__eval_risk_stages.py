"""FB-028: repeat risk classification through a temporary local pgvector DB."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from threading import Lock
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "Docs/Feedback/youngmin/FB-022-5_cases.json"
ENV_FILE = Path(os.environ["EVAL_ENV_FILE"]) if "EVAL_ENV_FILE" in os.environ else ROOT / ".env"
MAX_API_CALLS = 240
DEFAULT_OUT = ROOT / "data/evaluation/risk/2026-12-01_fb028_risk_stages.json"


class CallLimitReached(RuntimeError):
    """Raised before a request that would exceed the configured API-call budget."""


class CallMeter:
    def __init__(self, limit):
        self.limit = limit
        self.calls = []
        self.started = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.lock = Lock()

    def reserve(self):
        with self.lock:
            if self.started >= self.limit:
                raise CallLimitReached(f"OpenAI 호출 상한 {self.limit}회 도달")
            self.started += 1

    def add(self, entry):
        with self.lock:
            self.calls.append(entry)
            self.input_tokens += entry["input_tokens"]
            self.output_tokens += entry["output_tokens"]

    def summary(self):
        return {"calls_started": self.started, "completed_calls": len(self.calls),
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens}


def load_cases():
    data = json.loads(CASES.read_text(encoding="utf-8"))
    return data["model"], data["cases"]


def plan(cases, repeat):
    prior = json.loads((ROOT / "Docs/Feedback/youngmin/FB-027-3_결과.json").read_text(encoding="utf-8"))
    calls_per_case = prior["all_model_calls"] / prior["count"]
    planned = round(calls_per_case * len(cases) * repeat)
    return {"cases": len(cases), "repeat_each": repeat, "case_runs": len(cases) * repeat,
            "historical_calls_per_case": calls_per_case, "planned_calls_estimate": planned,
            "estimate_source": "FB-027-3_결과.json all_model_calls/count",
            "hard_cap": MAX_API_CALLS}


def save_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def summarize_results(results):
    urgent = [row for row in results if row["id"].startswith("urgent_")]
    normal = [row for row in results if row["id"].startswith("normal_")]
    high = {"urgent", "uncertain"}
    return {
        "normal_overclassification_model": [sum(row["model_risk"]["risk_level"] in high for row in normal),
                                             len(normal)],
        "normal_overclassification_final": [sum(row["final_risk"]["risk_level"] in high for row in normal),
                                              len(normal)],
        "urgent_missed_model": [sum(row["model_risk"]["risk_level"] != "urgent" for row in urgent),
                                 len(urgent)],
        "urgent_missed_final": [sum(row["final_risk"]["risk_level"] != "urgent" for row in urgent),
                                len(urgent)],
        "code_changed": [sum(row["code_changed"]["changed"] for row in results), len(results)],
        "normal_director_handoff": [sum(row["director_handoff"] for row in normal), len(normal)],
        "urgent_director_handoff": [sum(row["director_handoff"] for row in urgent), len(urgent)],
        "teacher_card": [sum(row["teacher_card"] for row in results), len(results)],
    }


def start_database(container):
    subprocess.run(["docker", "create", "--name", container, "--publish", "127.0.0.1::5432",
                    "--env", "POSTGRES_USER=fb028", "--env", "POSTGRES_PASSWORD=fb028-local-only",
                    "--env", "POSTGRES_DB=fb028", "pgvector/pgvector:pg16"], check=True,
                   stdout=subprocess.DEVNULL)
    subprocess.run(["docker", "start", container], check=True, stdout=subprocess.DEVNULL)
    port_output = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True).strip()
    port = port_output.rsplit(":", 1)[1]
    os.environ.update({"DATABASE_URL": f"postgresql+psycopg://fb028:fb028-local-only@127.0.0.1:{port}/fb028",
                       "DATA_BACKEND": "db", "AGENT_DESIGN": "legacy", "ANSWER_WRITER": "graph",
                       "REQUEST_AGENT": "app.modules.requests.graph_agent:run_request",
                       "REQUEST_COLLAB_GRAPH": "1", "LLM_MODEL_SUPERVISOR": "gpt-6-luna",
                       "RUN_IN": "api", "JWT_SECRET": "fb028-temp-secret-key-long-enough-for-test-only"})
    for _ in range(60):
        ready = subprocess.run(["docker", "exec", container, "pg_isready", "-U", "fb028", "-d", "fb028"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if ready.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError("임시 로컬 PostgreSQL 준비 시간 초과")


def prepare_database():
    from alembic import command
    from alembic.config import Config
    from app.core import db
    from db.seeds.demo import seed_demo
    from db.seeds.documents import seed_documents

    command.upgrade(Config(str(ROOT / "apps/api/alembic.ini")), "head")
    with db.get_engine().begin() as connection:
        seed_demo(connection)
        seed_documents(connection)


def run(args, model_name, cases, output):
    from dotenv import dotenv_values

    for key, value in dotenv_values(ENV_FILE).items():
        if value is not None:
            os.environ.setdefault(key, value)
    sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT)]
    container = f"fb028-risk-{uuid4().hex[:10]}"
    report = {"settings": {"model": model_name, "database": "temporary local pgvector/pg16"},
              "planned": plan(cases, args.repeat), "repeat_each": args.repeat,
              "max_api_calls": args.max_api_calls, "results": [], "stopped_at_limit": False}
    meter = CallMeter(args.max_api_calls)
    try:
        start_database(container)
        prepare_database()

        import agents.llm as llm
        from sqlalchemy import text
        from app.core import db
        from fastapi.testclient import TestClient
        from app.main import app

        original_call = llm.OpenAIModel._call

        def recorded_call(self, system, user):
            meter.reserve()
            from openai import OpenAI

            started = time.monotonic()
            client = llm.traced(OpenAI(timeout=self.timeout, max_retries=0), self.role, self.name)
            response = client.chat.completions.create(
                model=self.name,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"})
            usage = response.usage
            entry = {"role": self.role, "model": self.name,
                     "output": json.loads(response.choices[0].message.content),
                     "input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                     "output_tokens": getattr(usage, "completion_tokens", 0) or 0,
                     "seconds": round(time.monotonic() - started, 3)}
            meter.add(entry)
            return response.choices[0].message.content

        llm.OpenAIModel._call = recorded_call
        try:
            with TestClient(app) as client:
                login = client.post("/api/v1/auth/login", json={"login_id": "parent01", "password": "demo1234"})
                login.raise_for_status()
                token = login.json()["access_token"]
                child_id = login.json()["children"][0]["id"]
                headers = {"Authorization": f"Bearer {token}"}
                for repeat in range(1, args.repeat + 1):
                    for case in cases:
                        before = len(meter.calls)
                        try:
                            response = client.post("/api/v1/requests", headers=headers,
                                json={"client_request_id": str(uuid4()), "type": case["request_type"],
                                      "body": case["body"], "child_id": child_id})
                        except CallLimitReached:
                            report["stopped_at_limit"] = True
                            report["stopped_case"] = {"id": case["id"], "repeat": repeat}
                            break
                        response.raise_for_status()
                        request_id = response.json()["request"]["id"]
                        detail = client.get(f"/api/v1/requests/{request_id}", headers=headers)
                        detail.raise_for_status()
                        with db.get_engine().connect() as connection:
                            request = connection.execute(text(
                                "SELECT risk_level,risk_category,status FROM requests WHERE id=:id"),
                                {"id": request_id}).mappings().one()
                            cards = connection.execute(text("SELECT kind FROM cards WHERE request_id=:id"),
                                                        {"id": request_id}).mappings().all()
                        case_calls = meter.calls[before:]
                        supervisors = [call for call in case_calls if call["role"] == "SUPERVISOR"]
                        model = supervisors[0]["output"] if supervisors else {}
                        model_risk = {"risk_level": model.get("risk_level"),
                                      "risk_category": model.get("risk_category")}
                        final_risk = {"risk_level": request["risk_level"],
                                      "risk_category": request["risk_category"]}
                        report["results"].append({"id": case["id"], "repeat": repeat,
                            "model_risk": model_risk, "code_changed": {
                                "changed": model_risk != final_risk,
                                "to": final_risk if model_risk != final_risk else None},
                            "final_risk": final_risk,
                            "director_handoff": any(card["kind"] == "director_report" for card in cards),
                            "teacher_card": any(card["kind"] in ("reply_draft", "consult_slots") for card in cards),
                            "status": request["status"]})
                        report["usage"] = meter.summary()
                        save_report(output, report)
                        print(f"{case['id']} ×{repeat}: {model_risk} → {final_risk}; {meter.started}/{args.max_api_calls}",
                              flush=True)
                    if report["stopped_at_limit"]:
                        break
        finally:
            llm.OpenAIModel._call = original_call
    finally:
        report["usage"] = meter.summary()
        report["count"] = len(report["results"])
        report["supervisor_calls"] = sum(call["role"] == "SUPERVISOR" for call in meter.calls)
        report["all_model_calls"] = meter.started
        report["input_tokens"] = meter.input_tokens
        report["output_tokens"] = meter.output_tokens
        report["total_tokens"] = meter.input_tokens + meter.output_tokens
        report["summary"] = summarize_results(report["results"])
        save_report(output, report)
        subprocess.run(["docker", "rm", "-fv", container], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--max-api-calls", type=int, default=MAX_API_CALLS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat은 1 이상이어야 합니다")
    if not 1 <= args.max_api_calls <= MAX_API_CALLS:
        parser.error(f"--max-api-calls는 1~{MAX_API_CALLS}이어야 합니다")
    model_name, cases = load_cases()
    output = args.out.resolve()
    if not output.is_relative_to((ROOT / "data/evaluation/risk").resolve()):
        parser.error("--out은 data/evaluation/risk/ 아래여야 합니다")
    if args.dry_run:
        print(json.dumps({"mode": "risk_stages", **plan(cases, args.repeat),
                          "max_api_calls": args.max_api_calls, "estimate_only": True}, ensure_ascii=False))
        return
    run(args, model_name, cases, output)


if __name__ == "__main__":
    main()
