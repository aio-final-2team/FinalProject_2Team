"""저장된 호출 기록에서 비용을 다시 계산해요. 표준 출력은 집계 JSON이에요."""
from collections import Counter
from decimal import Decimal as D
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(sys.argv[1])
FOLDER = "data/evaluation/agent_compare/2026-12-16-150/"
REAL = FOLDER + "own-real/"
A, DEV, LEDGER = "ad2958df", "3bb2032f", "cd69b8bb"
MODEL = "gpt-6-luna"
FIELDS = ("prompt_tokens", "cached_tokens", "completion_tokens")
DAYS, CHILDREN, CLASS_SIZE, INQUIRIES_PER_DAY = 22, 100, 20, 50


def read(ref, path):
    return subprocess.check_output(["git", "-C", ROOT, "show", f"{ref}:{path}"])


def dollars(p, c, o, rate):
    return ((p - c) * D(rate) + c * D("0.01") + o * D("0.50")) / 1_000_000


def estimate(totals, units=1):
    p, c, o = (totals[k] for k in FIELDS)
    return [format(dollars(p, c, o, rate) * units / totals["n"], ".9f")
            for rate in ("0.10", "0.125")]


def aggregate(values):
    totals = {key: sum(v[key] for v in values) for key in ("calls", *FIELDS)}
    group = dict(n=len(values), **totals, mean_calls=str(D(totals["calls"]) / len(values)))
    group["usd_per_unit"] = estimate(group)
    return group


def n02_summary(selected):
    runs = sorted((s for s in selected if s["case"] == "N02"), key=lambda s: s["rep"])
    assert [(s["rep"], s["event"]) for s in runs] == [(1, "main"), (2, "main")]
    return dict(**aggregate(runs), class_size=CLASS_SIZE,
                by_role_per_run={"DOCUMENT": CLASS_SIZE, "CHECKER": CLASS_SIZE},
                runs=[dict(**s, usd_per_unit=estimate(dict(n=1, **s))) for s in runs])


def monthly(path):
    classes, remainder = divmod(CHILDREN, CLASS_SIZE)
    assert not remainder
    notes = {"sample": path["N"]["unit"], "N02": path["N"]["N02"]}
    return dict(days=DAYS, children=CHILDREN, class_size=CLASS_SIZE, classes=classes,
                closures_per_school=DAYS * classes, inquiries_per_day=INQUIRIES_PER_DAY,
                inquiries_per_school=DAYS * INQUIRIES_PER_DAY,
                notes_usd={key: dict(per_class=estimate(group, DAYS),
                                     per_school=estimate(group, DAYS * classes))
                           for key, group in notes.items()},
                inquiries_usd_per_school=estimate(path["Q"]["unit"], DAYS * INQUIRIES_PER_DAY))


def usage(calls):
    counts = Counter()
    for call in calls:
        assert call["requested_model"] == MODEL
        u = call["usage"]
        if not u:
            assert call["rejected"] and call["error_class"]
            continue
        assert call["returned_model"] == MODEL
        assert 0 <= u["cached_tokens"] <= u["prompt_tokens"]
        assert u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"]
        counts.update({k: u[k] for k in FIELDS})
    return dict(calls=len(calls), **{k: counts[k] for k in FIELDS})


def main():
    common = read(DEV, FOLDER + "scores.json")
    assert common == read(A, FOLDER + "scores.json") == read(LEDGER, FOLDER + "scores.json")
    dev = json.loads(common)["categories"]
    scores = json.loads(read(A, REAL + "scores.json"))["categories"]
    cases = {r["id"]: r for r in json.loads(read(A, FOLDER + "cases.json"))}
    groups = {"N": "알림장", "Q": "문의·민원"}
    data = {"ec2_month_usd": str(D("0.104") * 730), "model": MODEL, "develop": {}, "paths": {}}
    for slot, path in enumerate(("A", "B")):
        rows = [json.loads(line) for line in read(A, REAL + f"raw/live-{path}-real.jsonl").splitlines()]
        out = data["paths"][path] = {}
        for prefix, group in groups.items():
            subset = [r for r in rows if r["case_id"].startswith(prefix)]
            assert len(set((r["case_id"], r["rep"]) for r in subset)) == len(subset)
            assert all(cases[r["case_id"]]["category"] == group for r in subset)
            all_rows, selected, unit_calls = [], [], []
            for r in subset:
                events = {e["id"]: e for e in cases[r["case_id"]]["event"]}
                all_rows.append(usage([c for s in r["steps"] for c in s["calls"]]))
                for s in r["steps"]:
                    e = events[s["event_id"]]
                    if prefix == "N":
                        if e.get("triggers") != ["daily_note"] or "daily_note" in s["unavailable"]:
                            continue
                        assert len(s["cards"]) + s.get("batch_siblings", 0) == CLASS_SIZE
                        if path == "A" and r["case_id"] == "N02":
                            assert all(c["kind"] == "daily_note" for c in s["cards"])
                            assert Counter(c["role"] for c in s["calls"]) == {
                                "DOCUMENT": CLASS_SIZE, "CHECKER": CLASS_SIZE}
                    elif e.get("request_types") != ["inquiry"]:
                        continue
                    assert not s["unavailable"]
                    unit_calls.extend(s["calls"])
                    selected.append(dict(case=r["case_id"], rep=r["rep"], event=s["event_id"],
                                         **usage(s["calls"])))
            category = aggregate(all_rows)
            assert all(category[k] == scores[group][slot][k] for k in ("n", "calls", *FIELDS))
            out[prefix] = dict(category=category, unit=aggregate(selected), steps=selected)
            out[prefix]["by_role"] = dict(sorted(Counter(c["role"] for c in unit_calls).items()))
            out[prefix]["missing_usage"] = sum(not c["usage"] for c in unit_calls)
            out[prefix]["max_prompt_tokens"] = max(c["usage"]["prompt_tokens"] for c in unit_calls if c["usage"])
            if prefix == "N":
                out[prefix]["forty_calls"] = aggregate([s for s in selected if s["calls"] == 40])
                if path == "A":
                    out[prefix]["N02"] = n02_summary(selected)
            data["develop"][path + prefix] = {k: dev[group][slot][k] for k in ("n", "calls", *FIELDS)}
    data["monthly_A"] = monthly(data["paths"]["A"])
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
