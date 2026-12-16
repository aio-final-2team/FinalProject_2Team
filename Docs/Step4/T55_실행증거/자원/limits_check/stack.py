"""[TEST] 저장소 루트에서 control 또는 limited 하나만 실행. 서버 설정은 수정하지 않는다."""
import json
from datetime import datetime
import os
from pathlib import Path
from secrets import token_hex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "limits_check_media"
PROJECT = "yc-res-limits"
if sys.argv[1:] not in (["control"], ["limited"]):
    sys.exit("[TEST] stack.py control | limited")
mode = sys.argv[1]
output_name = os.getenv("YC_OUTPUT_NAME", mode + ("-isolated" if os.getenv("YC_PAUSE_BEAT") == "1" else ""))
if not output_name or Path(output_name).name != output_name:
    sys.exit("[TEST] YC_OUTPUT_NAME must be a file stem")
password = token_hex(16)
env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], DOCKER_HOST="unix:///var/run/docker.sock",
           API_IMAGE=PROJECT + ":local", POSTGRES_PASSWORD=password, JWT_SECRET=token_hex(32),
           DATABASE_URL=f"postgresql://yuchion:{password}@db:5432/yuchion", OPENAI_API_KEY=token_hex(),
           QA_TOOLS="true", QA_PASSWORD=token_hex(16), RUN_IN="worker", REQUEST_COLLAB_GRAPH="1",
           REQUEST_AGENT="app.modules.requests.graph_agent:run_request", ANSWER_WRITER="graph",
           ANSWER_GATHER="agent", LLM_MODEL_SUPERVISOR="gpt-6-luna", LLM_MODEL_MEMORY="gpt-6-luna",
           DAILY_NOTE_WRITER="graph", INSTALL_PHOTO_AI="1", INSTALL_EMBEDDING="1", EMBEDDING_MODEL="BAAI/bge-m3",
           SERVER_API_PORT="25821", CORS_ORIGINS="http://127.0.0.1:25821", VITE_API_BASE_URL="https://3-34-13-40.sslip.io",
           GIT_SHA=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())
dc = ["docker", "compose", "--env-file", "/dev/null", "-p", PROJECT, "--profile", "worker",
      "-f", "compose.yaml", "-f", "infra/team-server/compose.server.yaml", "-f", str(HERE / "compose.test.yaml")]
control = [*dc, "-f", str(HERE / "control.yaml")]
if mode == "control":
    dc = control


def resources():
    return {kind: len(subprocess.check_output(["docker", kind, "ls", "-q", *extra, "--filter",
            "label=com.docker.compose.project=" + PROJECT], env=env).splitlines())
            for kind, extra in [("container", ["-a"]), ("volume", []), ("network", [])]}


services = json.loads(subprocess.check_output([*dc, "config", "--format", "json"], env=env))["services"]
assert all(0 < float(s["cpus"]) <= 2 for s in services.values())
assert all(bool(services[k].get("mem_limit")) == (mode == "limited") for k in ("api", "worker", "worker-media"))
assert not any(resources().values())
if "YC_OUTPUT_NAME" in os.environ:
    snapshot = dict(tag="[TEST]", project=PROJECT, mode=output_name, phase="after media",
                    free_m_start=subprocess.check_output(["free", "-m"], text=True))
try:
    # 팀 서버처럼 문서 벡터가 있는 DB에서 두 조건 모두 시작한다. 시드 전용 작업은 2 CPU.
    subprocess.run([*dc, "up", "-d", "--no-build", "--wait", "db", "fixture"], env=env, check=True)
    setup = """from app.modules.requests.graph_agent import _database_uri
from langgraph.checkpoint.postgres import PostgresSaver
with PostgresSaver.from_conn_string(_database_uri()) as saver:
    saver.setup()"""
    cache = os.getenv("YC_VECTOR_CACHE")
    reuse = cache and Path(cache).is_file()
    seed = [*control, "run", "--rm", "--no-deps", "-T", "-e", "OMP_NUM_THREADS=2"]
    pg = [*dc, "exec", "-T", "db", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "yuchion", "-d", "yuchion"]
    if reuse:
        # 문서만 먼저 복원한다. 승인 답·QA 원 시드는 이어서 실제 임베딩 설정으로 생성한다.
        init = "python -m alembic -c apps/api/alembic.ini upgrade head && python -m db.seeds.demo && python -m db.seeds.documents"
        subprocess.run([*seed, "-e", "EMBEDDING_MODEL=", "--entrypoint", "bash", "api", "-ec", init],
                       env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*pg, "-c", "CREATE TEMP TABLE tmp(k text, v vector, model text, ver text)",
                        "-c", "COPY tmp FROM STDIN", "-c", """UPDATE document_chunks SET embedding=v,
                        embedding_model=model, embedding_version=ver FROM tmp WHERE md5(content)=k"""],
                       input=Path(cache).read_bytes(), env=env, check=True)
    subprocess.run([*seed, "api", "python", "-c", setup], env=env, check=True, stdout=subprocess.DEVNULL)
    if cache and not reuse:
        export = "COPY (SELECT DISTINCT md5(content),embedding,embedding_model,embedding_version FROM document_chunks) TO STDOUT"
        Path(cache).write_bytes(subprocess.check_output([*pg, "-c", export], env=env))
    verify = """SELECT count(embedding), md5(string_agg(md5(content)||embedding::text,'|' ORDER BY md5(content)))
                FROM document_chunks WHERE org_id='3d7b6a61-1c33-51d5-ad84-346f185d981d'"""
    count, digest = subprocess.check_output([*pg, "-c", verify], env=env, text=True).strip().split("|")
    print("[TEST] QA vectors", count, digest, flush=True)
    assert int(count) == 126
    subprocess.run([*dc, "up", "-d", "--no-build", "--wait", "--wait-timeout", "360"], env=env, check=True)
    def counters(service):
        script = "cd /sys/fs/cgroup && cat memory.peak memory.events"
        raw = subprocess.check_output([*dc, "exec", "-T", service, "sh", "-c", script], env=env, text=True)
        peak, *events = raw.splitlines()
        return dict(peak_bytes=int(peak), **{key: int(n) for key, n in map(str.split, events)})

    boot = {k: counters(k) for k in ("api", "worker", "worker-media")}
    print("[TEST] boot", boot, flush=True)
    raw = subprocess.check_output([sys.executable, HERE.parent / "load.py", "--local"], env=env)
    data = json.loads(raw)
    data["qa_vectors"] = dict(count=int(count), md5=digest, cache_hit=bool(reuse))
    data["cgroup"] = dict(boot=boot, inquiries={k: counters(k) for k in boot})
    print("[TEST] inquiries", data["failed"], data["drafts_checked"], data["cgroup"]["inquiries"], flush=True)
    # 5분 주기 점검이 시드 문의를 다시 보내지 않도록 미디어 구간에서만 beat를 멈춘다.
    data["beat_paused_for_media"] = os.getenv("YC_PAUSE_BEAT") == "1"
    if data["beat_paused_for_media"]:
        subprocess.run([*dc, "pause", "beat"], env=env, check=True, stdout=subprocess.DEVNULL)
    try:
        data["media"] = json.loads(subprocess.check_output([sys.executable, OUT / "media.py"], env=env))
    finally:
        if data["beat_paused_for_media"]:
            subprocess.run([*dc, "unpause", "beat"], env=env, check=True, stdout=subprocess.DEVNULL)
    data["cgroup"].update(end={k: counters(k) for k in boot})
    if "YC_OUTPUT_NAME" in os.environ:
        snapshot["observed_at"] = datetime.now().astimezone().isoformat()
        script = """cd /sys/fs/cgroup && for f in memory.{current,peak,max} memory.swap.{current,peak,max}
                    do echo "$f $(cat "$f")"; done; cat memory.events"""
        for service in boot:
            raw = subprocess.check_output([*dc, "exec", "-T", service, "bash", "-ec", script], env=env, text=True)
            snapshot[service] = dict(id=data["media"]["after"][service]["id"],
                                     **{key: int(n) for key, n in map(str.split, raw.splitlines())})
finally:
    subprocess.run([*dc, "down", "-v"], env=env, check=True)
    left = resources()
    print("[TEST]", left, flush=True)
    assert not any(left.values())
data["cleanup"] = left
if "YC_OUTPUT_NAME" in os.environ:
    snapshot["free_m_end"] = subprocess.check_output(["free", "-m"], text=True)
    (OUT / (output_name + "-cgroup.json")).write_text(json.dumps(snapshot, indent=2) + "\n")
(OUT / (output_name + ".json")).write_text(json.dumps(data, ensure_ascii=False).replace('}, {"t":', '},\n{"t":') + "\n")
print("[TEST]", mode, data["failed"], data["fixture"], data["logs"])
