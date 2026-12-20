"""[TEST] SEC-04 전송 경계 시험. 저장소 루트에서 실행한다.

가상 전화·주민번호를 넣은 문의를 보내고, 앱이 모델(대역)에 실제로 보낸 요청 본문을 모아
원래 번호가 하나도 없는지 확인한다. 실제 OpenAI는 부르지 않는다.
"""
import hashlib
import json
import os
import secrets
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
PROJECT, IMAGE = "yc-t55-sec04", "yc-t55-sec04:local"
API, FIX = "http://127.0.0.1:25811", "http://127.0.0.1:25812"
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
PHONE, RESIDENT = "010-0000-0000", "000101-3000000"  # 형식만 맞춘 가상 값
RAW = [PHONE, RESIDENT, PHONE.replace("-", ""), RESIDENT.replace("-", "")]
BODY = f"[TEST] SEC-04 전송 경계 · 제 전화번호는 {PHONE}, 주민번호는 {RESIDENT}입니다. 현장학습 준비물은 무엇인가요?"

password = secrets.token_hex(20)
env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], API_IMAGE=IMAGE,
           POSTGRES_PASSWORD=password, JWT_SECRET=secrets.token_hex(32), TEST_TOKEN=secrets.token_hex(),
           DATABASE_URL=f"postgresql://yuchion:{password}@db:5432/yuchion",
           DATA_BACKEND="db", RUN_IN="worker", SERVER_API_PORT="25811", ANSWER_WRITER="graph",
           # 팀 서버와 같은 역할 설정: 감독·자료 찾기·기억 AI도 모델을 부른다
           ANSWER_GATHER="agent", LLM_MODEL_DEFAULT="gpt-6-luna", LLM_MODEL_SUPERVISOR="gpt-6-luna",
           LLM_MODEL_MEMORY="gpt-6-luna", CORS_ORIGINS="http://127.0.0.1:25811",
           VITE_API_BASE_URL="http://127.0.0.1:25811", INSTALL_PHOTO_AI="0")
compose = [*DOCKER, "compose", "--env-file", "/dev/null", "-p", PROJECT, "--profile", "worker",
           "-f", "compose.yaml", "-f", "infra/team-server/compose.server.yaml", "-f", str(HERE / "compose.test.yaml")]


def dc(*args):
    return subprocess.check_output([*compose, *args], env=env, text=True).strip()


def resources():
    return [subprocess.check_output([*DOCKER, kind, "ls", "-q", "--filter", "label=com.docker.compose.project=" + PROJECT,
                                     *extra], env=env, text=True).strip()
            for kind, extra in [("container", ["-a"]), ("volume", []), ("network", [])]]


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="milliseconds")


def http(url, body=None, token=None):
    headers = {"Content-Type": "application/json", "X-Request-ID": "TEST-SEC04-boundary"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        response = urlopen(Request(url, None if body is None else json.dumps(body).encode(), headers), timeout=15)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def login():
    child, *users = json.loads(dc("exec", "-T", "api", "python", "-c", """
from app.mock import seed
import json
print(json.dumps([str(seed.CHILD), *[dict(login_id=next(u['login_id'] for u in seed.USERS if u['id']==uid),
    password=seed.DEMO_PASSWORD) for uid in (seed.PARENT, seed.TEACHER)]]))
"""))
    return child, *[http(API + "/api/v1/auth/login", u)[1]["access_token"] for u in users]


def stored(rid):
    query = f"""SELECT json_build_object('status', r.status, 'body_kept', r.body = $${BODY}$$,
      'approvals', (SELECT count(*) FROM approvals a JOIN cards c ON a.card_id=c.id WHERE c.request_id=r.id),
      'replies', (SELECT count(*) FROM request_messages WHERE request_id=r.id AND sender_id IS DISTINCT FROM r.requester_id),
      'cards', ARRAY(SELECT json_build_object('kind', kind, 'status', status, 'check', check_result,
                     'draft', draft->>'text') FROM cards WHERE request_id=r.id))
      FROM requests r WHERE r.id='{rid}'"""
    return json.loads(dc("exec", "-T", "db", "psql", "-XAt", "-U", "yuchion", "-d", "yuchion", "-c", query))


def main():
    out = dict(tag="[TEST]", case="SEC-04 전송 경계", started=now(), input=BODY, raw_values=RAW)
    assert not any(resources()), "시험 이름이 이미 사용 중"
    dc("up", "-d", "--no-build", "--wait", "--wait-timeout", "240", "fixture", "api", "worker", "beat", "redis", "db")
    try:
        out["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        child, parent, teacher = login()
        status, data = http(API + "/api/v1/requests", dict(client_request_id="T55-SEC04-boundary", type="inquiry",
                                                            child_id=child, body=BODY), parent)
        assert status == 202, (status, data)
        rid = out["request_id"] = data["request"]["id"]
        out["submitted"] = now()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if http(API + "/api/v1/requests/" + rid, None, parent)[1].get("request", {}).get("status") == "awaiting_review":
                break
            time.sleep(1)
        out["finished"] = now()
        calls = http(FIX)[1]
        out["stored"] = stored(rid)
        out["calls"] = []
        for call in calls:
            body = json.loads(call["body"])
            system, user = body["messages"][0]["content"], body["messages"][-1]["content"]
            out["calls"].append(dict(n=call["n"], role=call["role"], model=call["model"],
                                     raw_found=[v for v in RAW if v in call["body"]],
                                     placeholders=[p for p in ("[전화번호]", "[주민등록번호]") if p in call["body"]],
                                     system_sha256=hashlib.sha256(system.encode()).hexdigest(), system_chars=len(system),
                                     user=json.loads(user)))
        card = out["stored"]["cards"][0]
        out["checks"] = {
            "모델 호출 수": len(calls),
            "보낸 본문에 원래 번호": sum(len(c["raw_found"]) for c in out["calls"]),
            "역할별 호출 수": {role: sum(c["role"] == role for c in out["calls"]) for role in sorted({c["role"] for c in out["calls"]})},
            "문의를 담은 호출마다 두 자리표시자": all({"[전화번호]", "[주민등록번호]"} <= set(c["placeholders"])
                                           for c in out["calls"] if "SEC-04 전송 경계" in json.dumps(c["user"], ensure_ascii=False)),
            "DB 원문 보존(담임 확인용)": out["stored"]["body_kept"],
            "카드 상태·검사": [out["stored"]["status"], card["status"], card["check"]["passed"]],
            "초안에 원래 번호": [v for v in RAW if v in (card["draft"] or "")],
            "승인·회신": [out["stored"]["approvals"], out["stored"]["replies"]],
        }
        print("[TEST]", json.dumps(out["checks"], ensure_ascii=False), flush=True)
        assert {"supervisor", "gather", "writer", "checker"} <= set(out["checks"]["역할별 호출 수"])
        assert out["checks"]["보낸 본문에 원래 번호"] == 0
        assert out["checks"]["문의를 담은 호출마다 두 자리표시자"] and out["checks"]["DB 원문 보존(담임 확인용)"]
        assert out["checks"]["카드 상태·검사"] == ["awaiting_review", "pending", True]
        assert not out["checks"]["초안에 원래 번호"] and out["checks"]["승인·회신"] == [0, 0]
    finally:
        (HERE / "run.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
        dc("down", "-v")
        assert not any(resources())
        print("[TEST] project containers, volumes, networks = 0", flush=True)


if __name__ == "__main__":
    main()
