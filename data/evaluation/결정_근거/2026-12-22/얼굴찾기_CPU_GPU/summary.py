"""runs/의 원자료로 README의 표를 다시 만들어요. python summary.py"""
import json
from pathlib import Path
from statistics import median

PRICE = {"c7i": 0.4032, "t4": 0.647}  # 서울 리눅스 온디맨드, 달러/시간 (2026-12-22 조회)
NAME = {"c7i": "CPU 서버", "t4": "GPU 서버"}


def seconds(run, workers):
    data = json.loads((Path(__file__).parent / "runs" / f"{run}.json").read_text())
    rows = [r for r in data["runs"] if r["workers"] == workers]
    assert {r["faces"] for r in rows} == {546} and max(r["mismatch"] for r in rows) == 0
    return median(r["sec"] for r in rows), rows


for size, label in (("big", "휴대폰 크기"), ("small", "작은 사진")):
    for workers in (4, 8):
        cpu, gpu = seconds(f"c7i_{size}", workers)[0], seconds(f"t4_{size}", workers)[0]
        print(f"{label} 120장 · 동시 {workers}장: CPU 서버 {cpu:.1f}초, GPU 서버 {gpu:.1f}초, {cpu / gpu:.1f}배")
    for server in PRICE:
        hour = 120 / seconds(f"{server}_{size}", 8)[0] * 3600
        print(f"  {NAME[server]} 한 시간 {hour:,.0f}장 · 10분 {hour / 6:,.0f}장 · 1,000장에 ${PRICE[server] / hour * 1000:.4f}")
for size in ("small", "big"):
    rows = seconds(f"t4_{size}", 1)[1]
    print(size, "GPU 서버에서 한 장씩, 장당 ms:", {k: round(median(r[k] for r in rows) / 120 * 1000) for k in ("decode", "detect", "embed")})
    rows = seconds(f"t4_{size}", 8)[1]
    print(size, "동시 8장: CPU", median(r["host_cpu_pct"] for r in rows), "% GPU", median(r["gpu_util_avg"] for r in rows), "%")
