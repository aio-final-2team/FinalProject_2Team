"""저장소 루트에서 PYTHONPATH=apps/api python -m tools.insights.team_ledger [--github 증빙.json].

GitHub 내보내기 형식은 github()와 regression() 참조. 원격 접근 없이 현재 Git 판과 대조한다.
"""

import argparse
import json
import string
import subprocess
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.schedule import KST

WBS = "Docs/Step1/WBS.md"
QA = "Docs/QA/QA_2차_1207.md"


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def tables(source):
    for line in source.splitlines():
        if line.startswith("|") and line.endswith("|"):
            yield [v.strip() for v in line[1:-1].split("|")]


def tasks(source):
    return {r[0]: dict(owners={n.partition("(")[0].strip() for n in r[3].split("·")},
                       optional=r[1].startswith("[선택]"), required=r[1].startswith("[MVP]"),
                       reviewer=r[4], state=r[11], due=r[13], start=r[14], end=r[15])
            for r in tables(source) if len(r) == 16 and r[0].startswith("T") and r[0][1:].isdigit()}


def planning(source, history, extra, day):
    current = tasks(source)
    gantt, starts, changes = {}, {}, defaultdict(list)
    rank = next((r[-1].split()[0].split("→") for r in tables(source) if r[0].startswith("D26 ")), [])
    for key, t in current.items():
        end, due = t["end"], t["due"]
        delta = (date.fromisoformat(end) - date.fromisoformat(due)).days if end and due else None
        gantt[key] = dict(due=due or None, completed=end or None, days=delta)
        if not t["optional"]:
            continue
        start = t["start"]
        then = next((rows for at, rows in reversed(history) if at <= start), None)
        delayed = None
        if then and key in then:
            delayed = [k for k, v in then.items() if v["required"] and v["owners"] & then[key]["owners"]
                       and v["due"] and v["due"] < start and (not v["end"] or v["end"] > v["due"])]
        starts[key] = dict(start=start or None, delayed=delayed, count=len(delayed) if delayed is not None else None)
        previous = None
        for at, rows in history:
            state = rows.get(key, {}).get("state")
            if state != previous and (state == "보류" or (previous == "보류" and state)):
                changes[key].append((at, state == "보류"))
            previous = state
    for e in extra:
        if date.fromisoformat(e["date"]) <= day:
            changes[e["task"]].append((e["date"], e["held"]))
    holds = []
    for i, key in enumerate(rank, 1):
        start, periods = None, []
        for at, held in sorted(changes[key], key=lambda entry: entry[0]):
            if held and not start:
                start = at
            elif not held and start:
                periods.append((start, at))
                start = None
        if start:
            periods.append((start, None))
        days = sum(((date.fromisoformat(b) if b else day) - date.fromisoformat(a)).days for a, b in periods)
        holds.append(dict(task=key, rank=i, periods=periods, days=days if periods else None))
    return {95: starts, 96: holds, 253: gantt}


def task_ids(value, wbs):
    words = value.translate(str.maketrans({c: " " for c in string.punctuation + "·"})).split()
    return set(words).intersection(wbs)


def review(events):
    removed = set()
    first = reviewed = None
    reassigned = False
    for e in sorted(events, key=lambda event: event.get("submitted_at") or event.get("created_at") or ""):
        name = e["event"]
        who = (e.get("requested_reviewer") or e.get("requested_team") or {}).get("login") or (
            e.get("requested_team") or {}).get("slug")
        if name == "review_requested":
            first = first or e["created_at"]
            if who and removed and who not in removed:
                reassigned = True
        elif name == "review_request_removed":
            if who:
                removed.add(who)
        elif name == "reviewed" and first and e.get("submitted_at"):
            reviewed = e["submitted_at"]
            break
    wait = (datetime.fromisoformat(reviewed) - datetime.fromisoformat(first)).total_seconds() if reviewed else None
    return dict(requested=first, reviewed=reviewed, reassigned=reassigned if first else None, wait_seconds=wait)


def reviewer_changed(history, keys, timing):
    first, last = (datetime.fromisoformat(timing[k]).astimezone(KST).date().isoformat()
                   for k in ("requested", "reviewed"))
    for key in keys:
        earlier = {rows[key]["reviewer"] for at, rows in history if first <= at <= last and key in rows}
        previous = next((rows[key]["reviewer"] for at, rows in reversed(history) if at < first and key in rows), None)
        if previous:
            earlier.add(previous)
        if len(earlier) > 1:
            return True
    return False


def github(data, wbs, day, history=()):
    """prs = gh pr list --state merged --json number,mergedAt,title,body,closingIssuesReferences.
    timeline[PR 번호] = issues/N/timeline, jobs = actions/runs/N/jobs 의 jobs.
    accepted = 수용을 검증한 T 번호 배열. 누락한 자료는 미확인으로 둔다.
    """
    prs, waits, deployments, merged = [], [], [], set()
    for p in data.get("prs", []):
        if not p["mergedAt"] or datetime.fromisoformat(p["mergedAt"]).astimezone(KST).date() > day:
            continue
        number = p["number"]
        section = (p.get("body") or "").partition("## WBS 작업")[2].partition("\n## ")[0]
        keys = task_ids(p["title"] + " " + section, wbs)
        issues = []
        for issue in p["closingIssuesReferences"]:
            issues.append(issue["number"])
            title = issue.get("title") or data.get("issues", {}).get(str(issue["number"]), "")
            keys.update(task_ids(title, wbs))
        merged.update(keys)
        prs.append(dict(pr=number, tasks=sorted(keys), issues=issues))
        events = data.get("timeline", {}).get(str(number), [])
        timing = review(events)
        if timing["reviewed"] and reviewer_changed(history, keys, timing):
            timing["reassigned"] = True
        waits.append(dict(pr=number, **timing))
    for job in data.get("jobs", []):
        if not job["name"].startswith("Deploy to "):
            continue
        step = next((s for s in job["steps"] if s["name"].startswith("Deploy with ")), {})
        failed = next((s["number"] for s in job["steps"] if s["conclusion"] == "failure"), None)
        seconds = None
        if step.get("conclusion") == "success" and step.get("started_at") and step.get("completed_at"):
            seconds = (datetime.fromisoformat(step["completed_at"]) - datetime.fromisoformat(step["started_at"])).total_seconds()
        deployments.append(dict(environment=job["name"].removeprefix("Deploy to "), run=job["run_id"],
                                seconds=seconds, basis="step", failed_step=failed))
    linked = dict(prs=prs, unlinked_count=sum(not p["tasks"] for p in prs) if "prs" in data else None)
    complete = len(merged.intersection(data["accepted"])) if "accepted" in data and "prs" in data else None
    progress = dict(week=str(day - timedelta(days=day.weekday())), total=len(wbs),
                    merged=len(merged) if "prs" in data else None, verified=complete)
    return {90: linked, 93: waits, 234: deployments, 252: progress}


def regression(runs):
    """시간순 GitHub 시험판. suite는 비교할 설정을 제외한 실행 환경·시험 집합의 동일판 ID다."""
    groups, pairs, previous = [], [], {}
    for r in runs:
        for task, cases in r["cases"].items():
            seen = {q: status for q, status in cases.items() if status in ("passed", "failed")}
            failed = sorted(q for q, status in seen.items() if status == "failed")
            row = dict(task=task, run=r["id"], sha=r["sha"], suite=r["suite"], flag=r["flag"],
                       total=len(cases), executed=len(seen),
                       failed=len(failed), failed_ids=failed)
            groups.append(row)
            key = (task, r["sha"], r["suite"], frozenset(cases), frozenset(seen))
            prior = previous.get(key)
            if seen and prior and prior["flag"] is True and r["flag"] is False:
                pairs.append(dict(task=task, sha=r["sha"], suite=r["suite"], runs=[prior["run"], r["id"]], cases=sorted(seen),
                                  before=prior["failed"], after=len(failed)))
            previous[key] = row
    return groups, pairs


def qa(source, flag):
    items, demo = {}, {}
    verdict = None
    for row in tables(source):
        if row[0] == "ID":
            verdict = row.index("판정") if "판정" in row else None
            continue
        if verdict is None or len(row) <= verdict:
            continue
        key, _, last = row[0].partition("~")
        if not key[1:].isdigit():
            continue
        if last and key[0] == last[0] and last[1:].isdigit():
            for i in range(int(key[1:]), int(last[1:]) + 1):
                items[key[0] + str(i).zfill(len(key)-1)] = dict(passed=0, failed=0, rechecked=0, unknown=1)
            continue
        item = items.setdefault(key, dict(passed=0, failed=0, rechecked=0, unknown=0))
        state = row[verdict]
        item[{"PASS": "passed", "FAIL": "failed", "재확인": "rechecked"}.get(state, "unknown")] += 1
        if key.startswith("P"):
            demo[key] = dict(passed={"PASS": True, "FAIL": False}.get(state),
                             public={"넣음": True, "뺌": False}.get(row[verdict+1]), build_flag=flag)
    return {94: demo, 270: {key: dict(version=Path(QA).stem, **item) for key, item in items.items()}}


def report(data=None, as_of=None):
    from tools.insights.ledger_evaluations import evaluations

    data = data or {}
    day = as_of or datetime.fromisoformat(git("log", "-1", "--format=%cI").strip()).astimezone(KST).date()
    history = []
    for line in git("log", "--reverse", "--format=%cI %H", "--", WBS).splitlines():
        stamp, commit = line.split()
        at = datetime.fromisoformat(stamp).astimezone(KST).date()
        if at <= day:
            source = git("show", commit+":"+WBS)
            history.append((at.isoformat(), tasks(source)))
    if not history:
        raise ValueError("해당 날짜까지 등록한 WBS가 없어요.")
    groups, pairs = regression(data.get("regression", []))
    return (github(data, tasks(source), day, history) | planning(source, history, data.get("holds", []), day)
            | qa(git("show", "HEAD:" + QA), data.get("build_flag")) | {92: groups, 235: pairs}
            | evaluations(tables, data.get("stages", []), data.get("evidence_modes")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github", type=Path, help="GitHub PR·타임라인·작업·시험 증빙 JSON")
    parser.add_argument("--as-of", type=date.fromisoformat, help="주간 WBS와 병합 마감일 (KST, YYYY-MM-DD)")
    args = parser.parse_args()
    print(json.dumps(report(json.loads(args.github.read_text()) if args.github else {}, args.as_of),
                     ensure_ascii=False, indent=2))
