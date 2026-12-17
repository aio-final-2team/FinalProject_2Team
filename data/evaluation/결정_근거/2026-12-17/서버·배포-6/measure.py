"""[TEST] 로컬 소켓의 별도 중개기에 문의와 초안 대역만 보내요."""
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import threading
import time

import celery
import redis
from celery.contrib.testing.worker import start_worker

clock = time.monotonic_ns
jobs = {}
lock = threading.Lock()


def work(key):
    with lock:
        job = jobs[key]
        job["starts"].append(clock())
    time.sleep(2 if job["queue"]=="notes" else 0.05)
    with lock:
        job["ends"].append(clock())


def wait_for(condition, timeout=120):
    end = time.monotonic()+timeout
    while not condition():
        if time.monotonic()>end:
            raise TimeoutError
        time.sleep(.01)


def batch(mode, repeat):
    records = {}
    start = clock()
    for queue, count in (("notes",4),("default",16)):
        for i in range(count):
            key = f"{mode}-{repeat}-{queue}-{i}"
            row = jobs[key] = records[key] = dict(queue=queue,starts=[],ends=[],sent=clock())
            probe.apply_async(args=[key],queue=queue,task_id=key)
        if queue=="notes":
            wait_for(lambda: sum(bool(v["starts"]) for v in records.values()) >= (4 if mode=="shared" else 2))
    try:
        wait_for(lambda: all(v["ends"] for v in records.values()))
    except TimeoutError:
        pass
    wait_for(lambda: client.hlen("unacked")==0 and client.llen("notes")==client.llen("default")==0)
    stats = {}
    for queue in ("notes","default"):
        items = [r for r in records.values() if r["queue"]==queue]
        waits = sorted(round((r["starts"][0]-r["sent"])/1e6,3) for r in items if r["starts"])
        stats[queue] = dict(median_ms=round(median(waits),3),p95_ms=waits[math.ceil(.95*len(waits))-1],
                            missing=sum(not r["ends"] for r in items),
                            duplicates=sum(max(0,len(r["ends"])-1) for r in items))
    stats["elapsed_ms"] = round((max(t for r in records.values() for t in r["ends"])-start)/1e6,3)
    print(mode,repeat,stats,flush=True)
    return dict(mode=mode,repeat=repeat,stats=stats,records=records)


def run():
    global probe
    from app.worker import celery_app as source
    app = celery.Celery("isolated",broker=url,set_as_current=False)
    for key in ("worker_prefetch_multiplier","task_acks_late","task_reject_on_worker_lost",
                "task_ignore_result","task_default_queue","task_serializer","broker_transport_options"):
        app.conf[key] = source.conf[key]
    app.conf.broker_transport_options = dict(socket_connect_timeout=30, socket_timeout=30)
    assert app.conf.broker_url == url and app.conf.task_default_queue == "default"
    probe = app.task(name="test.wait",shared=False)(work)
    batches = []
    for mode,groups in (("shared",[(4,["default","notes"])]),("dedicated",[(2,["default"]),(2,["notes"])])):
        with ExitStack() as pool:
            for i,(size,queues) in enumerate(groups):
                pool.enter_context(start_worker(app,pool="threads",concurrency=size,queues=queues,
                    hostname=f"test{i}@localhost",perform_ping_check=False,use_eventloop=False,shutdown_timeout=90,loglevel="ERROR"))
            for rep in range(1,6):
                batches.append(batch(mode,rep))
    summary = {}
    for mode in ("shared","dedicated"):
        group = [b for b in batches if b["mode"]==mode]
        summary[mode] = {"elapsed_median_ms": median(b["stats"]["elapsed_ms"] for b in group)}
        for queue in ("default","notes"):
            rows = [r for b in group for r in b["records"].values() if r["queue"]==queue]
            waits = sorted((r["starts"][0]-r["sent"])/1e6 for r in rows if r["starts"])
            summary[mode][queue] = dict(count=len(rows),median_ms=round(median(waits),3),
                p95_ms=round(waits[math.ceil(.95*len(waits))-1],3),
                missing=sum(not r["ends"] for r in rows),duplicates=sum(max(0,len(r["ends"])-1) for r in rows))
    print(summary,flush=True)
    return dict(commit="ad2958df",celery=celery.__version__,redis=client.info()["redis_version"],
                task_ms={"default":50,"notes":2000},summary=summary,batches=batches)


with tempfile.TemporaryDirectory() as td:
    sock = Path(td)/"probe.sock"
    url = "redis+socket://"+str(sock)
    os.environ["CELERY_BROKER_URL"] = url
    process = subprocess.Popen(["redis-server","--dir",td,"--port","0","--unixsocket",str(sock),
        "--appendonly","yes","--save","","--loglevel","warning"],stdout=subprocess.DEVNULL)
    try:
        wait_for(sock.exists)
        client = redis.Redis(unix_socket_path=str(sock))
        assert client.ping()
        out = run()
        Path(__file__).with_name("results.json").write_text(json.dumps(out,indent=2)+"\n")
    finally:
        process.terminate()
        process.wait(timeout=60)
