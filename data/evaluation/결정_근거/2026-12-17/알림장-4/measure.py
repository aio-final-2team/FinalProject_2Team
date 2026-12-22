import json, os, resource, statistics, tempfile, time, threading, traceback
from pathlib import Path

os.environ.update(
    EVAL_ENV_FILE=os.devnull, NOTE_GATHER="off", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false"
)
from tools.eval_daily_note import payloads, Echo
from agents.graphs.daily_note import draft_daily_notes, concurrency
from agents.llm import ModelError

data = payloads()[0]
data["children"] = data["children"][:18]
for i, child in enumerate(data["children"]):
    child.update(memo=f"블록 {i + 1}개로 탑을 쌓았어요.", requests=[])
assert len(data["children"]) == 18 and concurrency() == 5


class TimedEcho(Echo):
    def __init__(self, fail):
        self.lock = threading.Lock()
        self.calls = self.active = self.peak = 0
        self.fail = fail

    def json(self, system, user):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(0.1)
            payload = json.loads(user)
            if self.fail and "draft" not in payload and payload["child_memo"] == data["children"][0]["memo"]:
                raise ModelError("test")
            return super().json(system, user)
        finally:
            with self.lock:
                self.active -= 1


def run(n, trial, fail):
    model = TimedEcho(fail)
    load = os.getloadavg()[0]
    start = time.perf_counter()
    notes = draft_daily_notes(data, model, model, workers=n)
    duration = time.perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    assert [r["child_id"] for r in notes] == [c["child_id"] for c in data["children"]]
    issues = [[check["kind"] for check in r["open_checks"]] for r in notes]
    ok = [
        any(line["key"] == "child" and line["value"] == c["memo"] for line in r["content"]["items"])
        for r, c in zip(notes, data["children"])
    ]
    assert model.peak <= n and len(notes) == 18
    return dict(
        trial=trial,
        workers=n,
        fail=fail,
        elapsed=duration,
        peak_mib=peak,
        load1=load,
        concurrent=model.peak,
        calls=model.calls,
        correct=sum(ok),
        checks=issues,
        errors=sum(any(k in ("draft_failed", "check_failed") for k in kinds) for kinds in issues),
    )


rows, summary = [], []
limits = [1, 3, 5, 8]
with tempfile.TemporaryDirectory(dir=".") as tmp:
    for i in range(6):
        for n in limits[i % 4 :] + limits[: i % 4]:
            path = Path(tmp) / f"{i}-{n}.json"
            pid = os.fork()
            if pid == 0:
                try:
                    path.write_text(json.dumps(run(n, i + 1, i == 5)))
                    os._exit(0)
                except BaseException:
                    traceback.print_exc()
                    os._exit(1)
            assert os.waitpid(pid, 0)[1] == 0
            rows.append(json.loads(path.read_text()))
for n in limits:
    normal = [r for r in rows if r["workers"] == n and not r["fail"]]
    (bad,) = [r for r in rows if r["workers"] == n and r["fail"]]
    summary.append(
        dict(
            workers=n,
            errors=sum(r["errors"] for r in normal),
            correct=sum(r["correct"] for r in normal),
            injected_errors=bad["errors"],
            injected_correct=bad["correct"],
            **{
                k: statistics.median(r[k] for r in normal)
                for k in ("elapsed", "peak_mib", "concurrent", "calls")
            },
        )
    )
Path(__file__).with_name("results.json").write_text(
    json.dumps(dict(commit="ad2958df", delay_seconds=0.1, children=18, summary=summary, rows=rows), indent=2)
    + "\n"
)
print("[TEST]", summary)
