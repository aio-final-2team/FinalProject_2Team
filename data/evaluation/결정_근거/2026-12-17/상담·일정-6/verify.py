"""등록 파일과 저장된 호출별 수치를 외부 전송 없이 대조해요."""
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import unicodedata

base = Path("data/fixtures/kg-demo-01/consult_audio")
scripts = {s["id"]: s for s in json.loads((base / "scripts.json").read_text())}
data = json.loads(Path(__file__).with_name("results.json").read_text())
files = {f["name"]: f for f in data["files"]}
assert set(files) == {"consult-01", "consult-02"}
for name, f in files.items():
    path = base / (name + ".mp3")
    s = scripts[name]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == s["sha256"] == f["sha256"]
    seconds = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                       "-of", "csv=p=0", str(path)])
    assert float(seconds) == f["seconds"]
    ref = unicodedata.normalize("NFC", "".join(line for _, line in s["lines"]))
    assert sum(c.isalnum() for c in ref) == f["chars"]
calls = data["calls"]
assert len(calls) == 20
assert {(r["name"], r["model"], r["run"]) for r in calls} == {
    (name, m, n) for name in files for m in (0, 1) for n in range(1, 6)}
for r in calls:
    f = files[r["name"]]
    assert "error" not in r and r["elapsed_s"] > 0
    assert r["estimated_usd"] == round(f["seconds"] * data["usd_per_minute"][r["model"]] / 60, 8)
    assert r["chars"] == f["chars"] - r["deleted"] + r["inserted"]
    assert r["edits"] == r["deleted"] + r["inserted"] + r["substituted"]
    assert len(bytes.fromhex(r["normalized_sha256"])) == 32
assert {(s["name"], s["model"]) for s in data["summary"]} == {
    (name, m) for name in [*files, "all"] for m in (0, 1)}
for s in data["summary"]:
    rows = [r for r in calls if s["name"] in ("all", r["name"]) and r["model"] == s["model"]]
    assert len(rows) == s["attempts"] == s["ok"]
    assert s["mean_s"] == round(statistics.mean(r["elapsed_s"] for r in rows), 4)
    for k in ("deleted", "inserted", "substituted", "edits", "estimated_usd"):
        assert s[k] == round(sum(r[k] for r in rows), 8)
    print("[TEST]", s["name"], s["model"], sum(files[r["name"]]["chars"] for r in rows), s)
