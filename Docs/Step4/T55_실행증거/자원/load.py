"""[TEST] QA tw 원만 사용. 기본은 팀 서버, --local은 격리 스택. stdout은 JSON."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from uuid import uuid4

ORG = "3d7b6a61-1c33-51d5-ad84-346f185d981d"  # qa_id("tw", seed.ORG)
BODY = "[TEST] 별빛반 12월 18일 재롱잔치 준비물로 어떤 양말을 챙기면 되나요?"
KST = timezone(timedelta(hours=9))
N = 16


def now():
    return datetime.now(KST).isoformat(timespec="milliseconds")


def run(*args):
    return subprocess.check_output(args, text=True, timeout=20).strip()


def sql(query):
    return run("docker", "exec", containers["db"], "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
               "-U", "yuchion", "-d", "yuchion", "-c", f"BEGIN READ ONLY; {query}; ROLLBACK")


def http(path, payload=None, token=None):
    trace = "[TEST] " + str(uuid4())
    headers = {"Content-Type": "application/json", "X-Request-ID": trace}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(base + "/api/v1/" + path, body, headers), timeout=60) as response:
        return response.status, json.load(response), response.headers.get("X-Request-ID")


def login():
    password = run("docker", "exec", containers["api"], "printenv", "QA_PASSWORD")
    names = sql(f"""SELECT login_id FROM users WHERE org_id='{ORG}' AND role='parent'
        AND login_id LIKE 'tw.parent-c4-%' ORDER BY login_id LIMIT {N}""").splitlines()
    if len(names) != N or not password:
        raise RuntimeError("[TEST] QA seed")
    for name in names:
        _, user, _ = http("auth/login", dict(login_id=name, password=password))
        if user["user"]["org_id"] != ORG or user["user"]["role"] != "parent":
            raise RuntimeError("[TEST] QA scope")
        yield user["access_token"], user["children"][0]["id"]


def inspect():
    result = {}
    for row in json.loads(run("docker", "inspect", *containers.values())):
        s, h = row["State"], row["HostConfig"]
        service = row["Config"]["Labels"]["com.docker.compose.service"]
        uptime = datetime.now(KST) - datetime.fromisoformat(s["StartedAt"].replace("Z", "+00:00"))
        result[service] = dict(id=row["Id"][:12], started=s["StartedAt"], uptime_s=int(uptime.total_seconds()),
                               running=s["Running"], restarts=row["RestartCount"], oom=s["OOMKilled"],
                               cpus=h["NanoCpus"] / 1e9, limit_MiB=h["Memory"] / 2**20)
    return result


def mib(value):
    n, unit = re.fullmatch(r"([\d.]+)(\w+)", value).groups()
    return round(float(n) * 1024 ** (["B", "KiB", "MiB", "GiB", "TiB"].index(unit) - 2), 3)


def sample(tick, start):
    item = dict(t=round(time.monotonic() - start, 3))
    if tick % 5 == 0:
        mem, swap = run("free", "-m").splitlines()[1:3]
        item["free_m"] = [list(map(int, line.split()[1:])) for line in (mem, swap)]
    # --no-stream 응답은 1초보다 늦을 수 있어 시작 시각을 고정하고 수집은 겹친다.
    lines = run("docker", "stats", "--no-stream", "--format", "json", *containers.values())
    names = {v: k for k, v in containers.items()}
    item["stats"] = {names[r["Name"]]: [float(r["CPUPerc"].rstrip("%")), mib(r["MemUsage"].split()[0])]
                     for r in map(json.loads, lines.splitlines())}
    item["end"] = round(time.monotonic() - start, 3)
    return item


def submit(i, account, prefix, start):
    token, child = account
    row = dict(n=i, sent=round(time.monotonic() - start, 3))
    try:
        code, data, trace = http("requests", dict(type="inquiry", child_id=child, body=BODY,
                                                 client_request_id=f"{prefix}-{i}"), token)
        row.update(http=code, trace=trace, id=data["request"]["id"])
    except Exception as exc:
        row.update(error=type(exc).__name__, http=getattr(exc, "code", None))
    return row


def states(prefix):
    rows = sql(f"""SELECT split_part(r.client_request_id,'-',2), r.status, r.created_at, min(e.created_at),
        round(extract(epoch FROM min(e.created_at)-r.created_at),3)
        FROM requests r LEFT JOIN events e ON e.request_id=r.id AND e.org_id=r.org_id AND e.action='checked'
        WHERE r.org_id='{ORG}' AND r.client_request_id LIKE '{prefix}-%' GROUP BY r.id""")
    return {int(i): dict(status=s, created=a, checked=b, seconds=float(d) if d else None)
            for i, s, a, b, d in (line.split("|") for line in rows.splitlines())}


def logs(service, since, until):
    # 로그 본문은 대상 호스트에서 버리고 줄 수만 보존한다.
    raw = subprocess.check_output(["docker", "logs", "--since", since, "--until", until, containers[service]],
                                  stderr=subprocess.STDOUT)
    return {k: sum(k.encode() in line for line in raw.splitlines())
            for k in ("ERROR", "Traceback", "POST https://api.openai.com", "POST http://fixture")}


def reset(prefix, since, token):
    other = sql(f"""SELECT count(*) FROM events e WHERE org_id='{ORG}' AND created_at>='{since}'
        AND NOT EXISTS (SELECT FROM requests r WHERE r.org_id=e.org_id AND r.id=e.request_id
            AND r.client_request_id LIKE '{prefix}-%')""")
    busy = sql(f"""SELECT count(*) FROM daily_note_inputs WHERE org_id='{ORG}'
        AND draft_status IN ('queued','running')""")
    if int(other) or int(busy):
        return dict(other_events=int(other), busy=int(busy))
    status, data, trace = http("qa/sandbox/reset", {}, token)
    if not re.fullmatch(r"\[TEST\] [0-9a-f-]{36}", trace):
        raise ValueError("trace")
    event = sql(f"""SELECT id FROM events WHERE org_id='{ORG}' AND detail->>'trace_id'='{trace}'
                    AND detail->>'tool'='qa_sandbox_reset'""")
    return dict(http=status, trace=trace, seeded=data["seeded"], remaining=len(states(prefix)),
                event_id=int(event) if event else None)


def measure():
    info = http("qa/info")[1]
    if not local and int(sql(f"""SELECT count(*) FROM events WHERE org_id='{ORG}'
                             AND created_at > now()-interval '5 minutes'""")):
        sys.exit("[TEST] QA tw 사용 중")
    accounts = list(login())
    prefix = "res" + uuid4().hex
    out = dict(tag="[TEST]", commit=info["commit"], switches=info["switches"], body=BODY,
               vcpu=int(run("nproc")), before=inspect(), started=now())
    start = time.monotonic() + 10
    end, deadline = None, 300
    jobs, samples, current = [], [], {}
    with ThreadPoolExecutor(24) as pool:
        for tick in range(-10, 331):
            time.sleep(max(0, start + tick - time.monotonic()))
            samples.append(pool.submit(sample, tick, start))
            if tick == 0:
                jobs = [pool.submit(submit, i, user, prefix, start) for i, user in enumerate(accounts, 1)]
            if tick > 0 and end is None:
                current = states(prefix)
                ready = sum(r["status"] == "awaiting_review" for r in current.values())
                if tick % 10 == 0 or ready == N:
                    print(f"[TEST] {tick}s {ready}/{N}", file=sys.stderr, flush=True)
                if ready == N or tick == deadline:
                    end = tick
            if end is not None and tick == end + 30:
                break
        out.update(finished=now(), stop_s=end, after=inspect())
    out["requests"] = [job.result() | current.get(i, {}) for i, job in enumerate(jobs, 1)]
    out["failed"] = sum(r.get("status") != "awaiting_review" or r["http"] != 202 for r in out["requests"])
    out["logs"] = {s: logs(s, out["started"], out["finished"]) for s in containers
                   if s == "api" or "worker" in s}
    out["samples"] = [s.result() if not s.exception() else dict(t=i, error=type(s.exception()).__name__)
                      for i, s in enumerate(samples, -10)]
    out["sample_errors"] = sum("error" in s for s in out["samples"])
    out["commit_end"] = http("qa/info")[1]["commit"]
    if local:
        out["drafts_checked"] = int(sql(f"""SELECT count(DISTINCT r.id) FROM requests r
            JOIN cards c ON c.request_id=r.id AND c.org_id=r.org_id WHERE r.org_id='{ORG}'
            AND r.client_request_id LIKE '{prefix}-%' AND c.check_result->>'passed'='true'
            AND length(c.draft->>'text')>0"""))
        with urlopen("http://127.0.0.1:25822", timeout=5) as reply:
            out["fixture"] = json.load(reply)
    else:
        try:
            out["reset"] = reset(prefix, out["started"], accounts[0][0])
        except Exception as exc:
            out["reset"] = dict(error=type(exc).__name__, code=getattr(exc, "code", None))
    return out


def connect(is_local):
    global base, containers, local
    local = is_local
    project = "yc-res-limits" if local else "yuchion-server"
    base = "http://127.0.0.1:25821" if local else "https://3-34-13-40.sslip.io"
    lines = run("docker", "ps", "--filter", "label=com.docker.compose.project=" + project,
                "--format", '{{.Label "com.docker.compose.service"}} {{.Names}}')
    containers = dict(line.split() for line in lines.splitlines())
    if len(containers) != len(lines.splitlines()) or not {"api", "worker", "db"} <= containers.keys():
        sys.exit("[TEST] 프로젝트나 복제 수 확인 필요")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true")
    local = parser.parse_args().local
    if not local and sys.argv[0] != "-":
        # 원격 디스크에는 스크립트나 결과 파일을 만들지 않는다.
        sys.exit(subprocess.run(["ssh", "-T", "yuchion", "python3 -"], input=Path(__file__).read_bytes()).returncode)
    connect(local)
    print(json.dumps(measure(), ensure_ascii=False).replace('}, {"t":', '},\n{"t":'))
