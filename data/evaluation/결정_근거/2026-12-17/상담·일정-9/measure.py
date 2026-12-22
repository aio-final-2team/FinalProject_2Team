"""[TEST] 가상 노선의 종점 도착을 세 시점에서 예측해요."""
import inspect
import json
from datetime import datetime, timedelta
from math import degrees, ceil
from pathlib import Path
from random import Random
from statistics import mean
from unittest.mock import patch
from tools.eval_compare import env

env.configure()
from app.core import bus

start = datetime(2026, 12, 7, 8, tzinfo=bus.KST)
def point(meters):
    return dict(latitude=36+degrees(meters/6371000), longitude=127.0)

def variant(n):
    if n == 5:
        return bus.view
    ns = vars(bus).copy()
    ns["now"] = lambda: bus.now()
    src = inspect.getsource(bus.view)
    assert src.count("positions[-5:]") == 1
    exec(src.replace("positions[-5:]", f"positions[-{n}:]"), ns)
    return ns["view"]

def simulate(route, rep, stops, lengths):
    # 운행마다 구간 속도·정차 길이와 위치 오차를 새로 뽑아요.
    seed = 120000 + route*10 + rep
    rand = Random(seed)
    run = dict(status="running", direction="inbound", stop_arrivals={})
    samples, legs = [], []
    x, elapsed = 0, 0
    def record():
        loc = point(x + rand.uniform(-8, 8))
        loc["recorded_at"] = start + timedelta(seconds=elapsed)
        samples.append(loc)
        bus.advance(run, stops, loc)
    record()
    for j, length in enumerate(lengths):
        target = sum(lengths[:j+1])
        speed = (3.5, 5.0, 6.5)[route%3] * rand.uniform(0.75, 1.25)
        dwell = rand.choice([10, 20, 30, 40, 50]) if j < len(lengths)-1 else 0
        legs.append(dict(speed_mps=speed, dwell_s=dwell))
        while x < target:
            x = min(target, x + 10*speed*rand.uniform(0.8, 1.2))
            elapsed += 10
            record()
        for _ in range(dwell//10):
            elapsed += 10
            record()
    assert len(run["stop_arrivals"]) == len(stops)
    actual = datetime.fromisoformat(run["stop_arrivals"][str(stops[-1]["id"])])
    return seed, legs, samples, int((actual-start).total_seconds())

methods = {str(n): variant(n) for n in (3, 5, 10)}
runs = []
for route in range(30):
    lengths = [650 + (route*83+j*137)%501 for j in range(5)]
    stops = [dict(id=j+1, stop_order=j+1, **point(sum(lengths[:j+1]))) for j in range(5)]
    schedule = sum(lengths)/bus.DEFAULT_SPEED + (len(stops)-1)*bus.STOP_SECONDS
    for rep in range(3):
        seed, legs, samples, actual = simulate(route, rep, stops, lengths)
        run = dict(status="running", direction="inbound", stop_arrivals={})
        checks = []
        for index, sample in enumerate(samples):
            bus.advance(run, stops, sample)
            ahead = actual - index*10
            if ahead not in (300, 180, 60):
                continue
            estimates = {"fixed": round(schedule, 3)}
            with patch.object(bus, "now", return_value=sample["recorded_at"]):
                for key, fn in methods.items():
                    history = samples[index+1-int(key):index+1]
                    assert len(history) == int(key)
                    result = fn(run, stops, history, stops[-1]["id"])
                    assert result["status"] == "running"
                    estimates[key] = round((result["estimated_arrival_at"]-start).total_seconds(), 3)
            errors = {k: round(abs(v-actual), 3) for k, v in estimates.items()}
            checks.append(dict(ahead_s=ahead, arrival_estimate_s=estimates, abs_error_s=errors))
        assert [c["ahead_s"] for c in checks] == [300, 180, 60]
        runs.append(dict(route=route+1, repetition=rep+1, seed=seed, lengths_m=lengths, legs=legs,
                         arrival_s=actual, checks=checks))

def metrics(errors):
    return dict(n=len(errors), mae_s=round(mean(errors), 2), p90_s=round(sorted(errors)[ceil(.9*len(errors))-1], 2),
                within60=sum(x <= 60 for x in errors))
totals = {k: {t: metrics([c["abs_error_s"][k] for r in runs for c in r["checks"]
                           if t=="all" or c["ahead_s"]==t]) for t in ("all", 300, 180, 60)}
          for k in [*methods,"fixed"]}
assert len(runs) == 90
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", totals=totals, runs=runs), indent=2)+"\n")
print(totals)
