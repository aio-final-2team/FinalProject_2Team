"""지정한 Compose 프로젝트의 부하 구간만 읽는다. 사용법은 load_stats.py 프로젝트명 초."""
import json
import subprocess
import sys
import time
from collections import defaultdict


def summarize(samples, exits):
    peaks = defaultdict(lambda: dict(cpu_peak=None, memory_peak=None, forced_exits=0))
    for batch in samples:
        for row in batch:
            peak = peaks[row["Service"], row["ID"]]
            if not row["CPUPerc"].endswith("%"):
                continue  # 종료 중인 컨테이너는 다음 종료 이력으로 집계한다.
            size = row["MemUsage"].split()[0]
            unit = size.lstrip("0123456789.")
            value = float(size.removesuffix(unit)) * 1024 ** ("B", "KiB", "MiB", "GiB", "TiB").index(unit)
            peak["memory_peak"] = max(peak["memory_peak"] or 0, round(value))
            peak["cpu_peak"] = max(peak["cpu_peak"] or 0, float(row["CPUPerc"].rstrip("%")))
    for event in exits:
        actor = event["Actor"]
        attr = actor["Attributes"]
        peak = peaks[attr["com.docker.compose.service"], actor["ID"]]
        peak["forced_exits"] += int(attr.get("exitCode") == "137")
    return peaks


def docker(*args):
    # 목록을 읽은 직후 사라진 컨테이너가 있어도 다른 컨테이너의 표본과 종료 이력을 보존한다.
    result = subprocess.run(["docker", *args], stdout=subprocess.PIPE, text=True, timeout=20, check=args[0] != "stats")
    return result.stdout.splitlines()


def measure(project, seconds):
    label = "label=com.docker.compose.project=" + project
    start, batches = time.time(), []
    while time.time() < start + seconds:
        names = docker("ps", "--filter", label, "--no-trunc", "--format", '{{.ID}} {{.Label "com.docker.compose.service"}}')
        services = dict(line.split() for line in names)
        if services:
            rows = docker("stats", "--no-trunc", "--no-stream", "--format", "{{json .}}", *services)
            batches.append([dict(r, Service=services[r["ID"]]) for r in map(json.loads, rows)])
        time.sleep(1)
    end = time.time()
    exits = docker("events", "--since", str(start), "--until", str(end), "--filter", label,
                   "--filter", "event=die", "--format", "{{json .}}")
    for (service, key), result in summarize(batches, map(json.loads, exits)).items():
        print(json.dumps(dict(start=start, end=end, service=service, container=key, **result)))


if __name__ == "__main__":
    measure(sys.argv[1], int(sys.argv[2]))
