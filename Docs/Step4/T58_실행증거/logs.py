"""[TEST] Docker의 UTC 시각을 유지하고 시험 대상과 관련된 줄만 남긴다."""
from datetime import datetime, timedelta
import json
import re
import subprocess

from probe import A, B, dc, now
from stack import DOCKER, PROJECT


def read(folder, name):
    return json.loads((folder / f"{name}.json").read_text())


def stamp(value):
    return datetime.fromisoformat(value)


def collect():
    a, b = [read(folder, "run")["observations"] for folder in (A, B)]
    boundary = stamp(b[0]["at"]) - timedelta(seconds=1)
    after = stamp(next(row["at"] for row in b if row["step"] == "timeout_off")) + timedelta(seconds=20)
    lines = {A: [], B: []}
    summary = dc("exec", "-T", "db", "psql", "-XAt", "-U", "yuchion", "-d", "yuchion", "-c", """
        SELECT json_build_object('at',e.created_at,'all',count(*),
            'test',count(*) FILTER (WHERE r.client_request_id LIKE 'T58-%'))
        FROM events e JOIN requests r ON r.id=e.request_id WHERE e.action='agent_requeued'
        GROUP BY e.created_at ORDER BY e.created_at
    """)
    batches = [json.loads(row) for row in summary.splitlines()]
    (A / "batches.json").write_text(json.dumps(dict(tag="[TEST]", incident="T58-INC-01", at=now(),
        agent_requeued=batches), indent=2) + "\n")
    other = [stamp(r["at"]) for r in batches if not r["test"]]
    ids = {}
    for folder, rows in [(A, a), (B, b)]:
        ids[folder] = {row["id"] for row in rows if row["step"] == "submit"}
        ids[folder].update(card["id"] for row in rows for card in row.get("cards", []))
    observations = [stamp(r["at"]) for r in a + b if r["step"] == "detail"]
    observations += [stamp(read(f, "waiting")["at"]) for f in (A, B)]
    observations += [stamp(r["at"]) for r in read(A, "first_sweep")["observations"] if r["step"] == "detail"]
    for service in ["db", "worker", "beat", "fixture", "api"]:
        raw = subprocess.check_output([*DOCKER, "logs", "--timestamps", f"{PROJECT}-{service}-1"],
                                      text=True, stderr=subprocess.STDOUT)
        for line in raw.splitlines():
            if not re.match(r"^\d{4}-", line):
                continue
            at = stamp(line.split()[0])
            if at < stamp(a[0]["at"]) - timedelta(seconds=2):
                continue
            dest = B if boundary <= at < after else A
            if service == "fixture" and "[TEST]" not in line and "StopIteration" not in line:
                continue
            if service in ("worker", "fixture") and "yuchion.sweep[" not in line and "StopIteration" not in line:
                if any(-.05 < (at - t).total_seconds() < 10 for t in other):
                    continue
            if service == "db" and not re.search("shutdown request|system is shut down|ready to accept", line):
                continue
            if service == "worker" and not re.search(r"Task yuchion\.(request_agent|sweep)\[|HTTP Request: POST http://fixture|^\S+ sqlalchemy.exc.OperationalError", line):
                continue
            if service == "beat" and "missing-cards-and-drafts" not in line:
                continue
            if service == "api":
                if any(key in line for key in ids[B]):
                    dest = B
                elif any(key in line for key in ids[A]):
                    dest = A
                elif "GET /health " in line:
                    if not stamp(a[0]["at"]) <= at < boundary:
                        continue
                elif not re.search(r"TEST-T58|sqlalchemy.exc.OperationalError|POST /api/v1/requests HTTP", line):
                    continue
                if "GET /api/v1/requests/" in line and "200 OK" in line:
                    if not any(0 <= (t - at).total_seconds() <= 1.5 for t in observations):
                        continue
            line = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}(:\d+)?\b", "[masked]", line)
            lines[dest].append((at, service, line))
    for folder, records in lines.items():
        incident = read(folder, "run")["incident"]
        with (folder / "docker.log").open("w") as out:
            for at, service, line in sorted(records):
                print("[TEST]", incident, service, line, file=out)
        print("[TEST]", incident, len(records), "lines")


if __name__ == "__main__":
    collect()
