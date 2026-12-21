"""저장소의 실행 증빙에서 판·건수·시간만 읽는다. 압축 파일 안의 코드는 실행하지 않는다."""

import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from zipfile import ZipFile

EVAL = Path("data/evaluation")


def load(path):
    return json.loads(path.read_bytes())


def stages(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("version"), row["stage"]].append(row)
    for (version, stage), cases in groups.items():
        known = [c["roles"] for c in cases if c.get("roles") is not None]
        yield dict(version=version, stage=stage, distinct_roles=len(set().union(*known)) if known else None,
                   missing_roles=len(cases) - len(known), passed=sum(c["passed"] is True for c in cases),
                   total=len(cases))


def mentor():
    for line in (EVAL / "a_switch/mentor7/cases.jsonl").read_text().splitlines():
        case = json.loads(line)
        passed = not case["error"] and not any(case["combined"][k] for k in
                                                ("invalid", "conflict", "approval", "duplicate", "missing"))
        yield dict(version="mentor7", stage="parallel" if case["parallel"] else "sequential",
                   roles=case.get("roles"), passed=passed)


def risks():
    from tools.eval_risk_stages import summarize_results

    groups = defaultdict(list)
    for path in sorted((EVAL / "risk").glob("*_risk_stages.json")):
        run = load(path)
        for row in run["results"]:
            version = row.get("prompt_version") or run["settings"].get("prompt_version")
            groups[version, None if version else path.stem].append(row)
    for (version, unversioned_run), rows in groups.items():
        summary = summarize_results(rows)
        missed, n = summary["urgent_missed_model"]
        final, _ = summary["urgent_missed_final"]
        yield dict(unversioned_run=unversioned_run, prompt_version=version, urgent_total=n,
                   missed_model=missed, missed_final=final, rate_model=missed/n if n else None,
                   rate_final=final/n if n else None)


def photos():
    """eval_faces.evaluate와 같은 순서로 표본을 뽑고 파생 사진도 시험에서 뺀다."""
    root = Path("data/fixtures/virtual_photos")
    manifest = load(root / "manifest.json")
    registered = {r["file"]: r for r in manifest["photos"]}
    files = {str(p.relative_to(root)) for p in root.rglob("*.jpg")}
    verified = files & registered.keys()
    counts = {r["file"]: len(r["faces"]) for r in load(root / "face_embeddings.json")["photos"].values()}
    rng, train = random.Random(0), set()
    for child in manifest["children"]:
        solo = [k for k, v in registered.items() if k in verified and v["kind"] == "solo"
                and v["children"][0]["key"] == child["key"] and counts.get(k) == 1]
        train.update(rng.sample(solo, min(4, len(solo))))
    excluded = Counter(registered[k]["kind"] for k in verified if registered[k]["kind"].startswith("face_")
                       or registered[k]["kind"] == "class_wide")
    excluded["derived"] = sum(registered[k].get("from") in train for k in verified)
    return dict(version=manifest["generated"], verified=len(verified), unknown=len(files - verified),
                missing=len(registered) - len(verified), training=len(train), excluded=excluded,
                test=len(verified) - len(train) - excluded.total())


def scores():
    """함수 정의 strict와 정답지의 엄격 채점을 구분한다. 조회 허용 평균은 합계가 유일할 때만 복원한다."""
    totals, lenient = defaultdict(Counter), {}
    for path in [Path("Docs/Step1/assets/T05/eval_bfcl.zip"), *sorted((EVAL / "T05").glob("*.zip"))]:
        with ZipFile(path) as z:
            for name in z.namelist():
                if name.endswith("/summary.csv"):
                    for r in csv.DictReader(z.read(name).decode("utf-8-sig").splitlines()):
                        n = int(r["team30_runs"])
                        if n < 10:
                            lenient[r["model"], n] = round(float(r["team30_lenient"]) * n)
                if not name.endswith("/run.json") or "-full" not in name:
                    continue
                run = json.loads(z.read(name))
                tally = run.get("totals") or run["tally"]
                family = "bfcl" if "bfcl" in name else "team"
                version = run.get("spec_version") or run.get("version") or run.get("revision") or run["grader"]
                key = family, version, path.stem, run["requested_model"], run.get("prompt_version")
                totals[key].update(runs=1, passed=tally.get("PASS", 0), total=sum(tally.values()))
    for (family, version, archive, model, prompt), s in totals.items():
        yield dict(family=family, version=version, archive=archive, model=model, prompt=prompt,
                   strict=archive != "t05_model_runs_1117", strict_passed=s["passed"],
                   lenient_passed=lenient.get((model, s["runs"])) if version == "0.3" else None,
                   total=s["total"], runs=s["runs"])


def comparison(tables):
    """공통 실행기에서 한 번에 본 도구 수의 최댓값으로 사건을 한 번씩만 센다."""
    from agents.compare.designs import DESIGNS

    folder = EVAL / "agent_compare/2026-12-16-150"
    traces, limits, groups = {}, Counter(), defaultdict(list)
    for path in sorted((folder / "raw").glob("live-AB-*.jsonl")):
        for line in path.read_text().splitlines():
            r = json.loads(line)
            traces[r["design"], r["case_id"], r["rep"]] = [d for s in r["steps"] for d in s.get("dispatches", [])]
    for row in load(folder / "scores.json")["rows"]:
        if row["category"] == "시연":
            continue
        design = row["design"]
        workers = traces[design, row["case_id"], row["rep"]]
        limits[design] += sum(w["end"] == "step_limit" for w in workers)
        maximum = max((len(DESIGNS[design].roles[w["actor"]].tools) for w in workers), default=0)
        groups[design, maximum].append(row)
    sizes = [dict(design=d, tools=n, total=len(rows), completion_rate=mean(r["passed"] for r in rows),
                  avg_seconds=mean(r["seconds"] for r in rows), avg_tokens=mean(r["total_tokens"] for r in rows))
             for (d, n), rows in sorted(groups.items())]
    reasons = [r for r in tables((folder / "CASES_REVIEW.md").read_text()) if r[0] == "탈락"]
    flagged = {key.strip() for row in reasons for key in row[2].split(",")}
    return {255: sizes, 257: dict(version=folder.name, reasons=len(reasons),
            excluded=len(flagged - {c["id"] for c in load(folder / "cases.json")}),
            limits=[dict(design=k, step_limit=v) for k, v in sorted(limits.items())])}


def rewrites():
    counts = defaultdict(Counter)
    for path in sorted((EVAL / "daily_note/runs").glob("*_nd09_*448.json")):
        for r in load(path)["cases"]:
            n = r["rewrite_count"]
            counts[path.stem, n].update(total=1, corrected=int(n > 0 and r["pass"] and r["end"] != "handoff"),
                                         handoff=int(r["end"] == "handoff"))
    for path in Path("Docs/Step3/T38_증빙/cases").glob("*.json"):
        r = load(path)
        if "writer" not in r:  # 알림장 재작성 사건이 아닌 증빙(투약·귀가 완료, 구조 시험)은 세지 않는다
            continue
        n = len(r["writer"]) - 1
        end = (r.get("graph") or r["note"])["end"]
        counts["CARE", n].update(total=1, corrected=int(n > 0 and end == "done"), handoff=int(end == "handoff"),
                                  blocked=int(r.get("blocked_send") == 409), attempts=int("blocked_send" in r))
    return [dict(version=v, rewrites=n, total=c["total"], corrected=c["corrected"], handoff=c["handoff"],
                 blocked=c["blocked"] if c["attempts"] else None, send_attempts=c["attempts"])
            for (v, n), c in sorted(counts.items())]


def evidence(tables, modes=None):
    rows = {}
    for root in Path("Docs/Step4").glob("T*_실행증거"):
        for row in tables((root / "README.md").read_text()):
            key = row[0]
            if not key.startswith(("MA-", "SEC-")):
                continue
            files = [p for p in root.iterdir() if p.name in row[2]]
            run = next((load(p) for p in files if p.suffix == ".json"), {})
            cases = run.get("cases") or run.get("results") or []
            passed = None
            if cases:
                passed = sum(c["pass"] is True for c in cases)
            elif files and key.startswith("SEC-"):
                passed = row[1].count("`test_") if row[3].startswith("통과") else None
            elif files:
                words = files[0].read_text().replace(",", " ").split()
                passed = next((int(a) for a, b in zip(words, words[1:]) if b == "passed" and a.isdigit()), None)
            mode = {"openai": "live", "mock": "mock"}.get(run.get("model"))
            supplied = (modes or {}).get(key)
            if files and mode is None and supplied in ("live", "mock"):
                mode = supplied
            rows[key] = dict(mode=mode,
                             passed=passed, evidence=bool(files), trace=any(c.get("trace") for c in cases),
                             capture=any(p.suffix == ".png" for p in files))
    return rows


def evaluations(tables, ci, modes=None):
    return {89: list(stages([*mentor(), *ci])), 110: list(risks()), 149: photos(), 254: list(scores()),
            **comparison(tables), 266: rewrites(), 267: evidence(tables, modes)}
