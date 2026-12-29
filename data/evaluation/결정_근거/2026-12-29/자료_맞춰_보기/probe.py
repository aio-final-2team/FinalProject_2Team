"""[TEST] S3 자료 맞춰 보기: develop의 find_conflicts와 새 판을 같은 문항으로 번갈아 돌린다. DB·서버·발송이 필요 없다.

  python probe.py --old <옛 코드> --new <새 코드> --out results.jsonl [--ids ex3-01 …] [--repeat 3] [--offline]
두 판은 패키지 이름이 같아서 판마다 다른 프로세스로 돌린다. 결과는 한 줄에 하나(JSONL)이고 마지막 줄이 요약이다."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

HERE, MARK = Path(__file__).resolve().parent, "@@probe "
FREEZES = ("FREEZE.sha256", "FREEZE_long.sha256")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def frozen():
    for line in [line for name in FREEZES for line in (HERE / name).read_text().splitlines()]:
        digest, name = line.split()
        if sha256((HERE / name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"고정 파일이 달라요 {name}")
    cases, demo, long = (json.loads((HERE / name).read_text()) for name in ("cases.json", "demo.json", "cases_long.json"))
    return cases + long, demo


def uploads(case, demo):
    """(올린 순서대로 놓은 자료들, 처음 맞춰 볼 자리). 긴 글 문항은 시연 자료 하나에 줄을 묻고 마지막 자료만 맞춘다."""
    given = case["input"]
    if case["group"] == "demo":
        return demo, 1
    if case["group"] == "long":
        old = [dict(d, body=f"{d['body'].rstrip()}\n{given['line']}") if d["id"] == given["into"] else d for d in demo]
    else:
        old = [dict(d, id=f"old-{n}") for n, d in enumerate(given["old"])]
    return [*old, dict(given["new"], id="new")], len(old) if case["group"] == "long" else 1


def overlap(a, b):
    return not a["rooms"] or not b["rooms"] or bool(set(a["rooms"]) & set(b["rooms"]))


# ── 판마다 도는 쪽 ──

def failure(error):
    """외부 응답 글은 남기지 않고 까닭만 적는다."""
    cause = error.__cause__ or error
    name = type(cause).__name__.lower()
    if "timeout" in name or isinstance(cause, TimeoutError):
        return "timeout"
    if getattr(cause, "status_code", None):
        return f"http_{cause.status_code}"
    if "connection" in name or "응답 없음" in str(error) or isinstance(cause, IndexError):
        return "no_response"
    return "bad_format" if isinstance(error, (TypeError, ValueError, KeyError)) else "other"


def old_worker(offline):
    from app.modules.documents.conflicts import extract_facts, find_conflicts
    from app.modules.documents.parsing import DocumentMeta, ParsedDocument, split_chunks

    def parsed(doc):
        meta = DocumentMeta(id=doc["id"], title=doc["title"], doc_type=doc["doc_type"], kindergarten_id="[TEST]",
                            classroom_keys=tuple(doc["rooms"]), effective_from=date.fromisoformat(doc["effective_from"]),
                            visibility=doc.get("visibility", "all"), source="virtual", is_virtual=True)
        return ParsedDocument(meta, doc["body"], sha256(doc["body"].encode()).hexdigest(), tuple(split_chunks(doc["body"])))

    def lines(doc, label, value):  # 옛 판은 값을 ISO로 바꿔 내서, 그 값이 나온 원문 줄로 정답과 견준다
        return [f.text for f in extract_facts(doc) if (f.label, f.value) == (label, value)]

    def compare(new, others):
        new, others = parsed(new), {d["id"]: parsed(d) for d in others}
        found = [dict(what=c.label, closed=None, docs=[new.meta.id, c.other_document_id],
                      new=lines(new, c.label, c.value), old=lines(others[c.other_document_id], c.label, c.other_value))
                 for c in find_conflicts(new, list(others.values()))]
        return dict(found=found)

    return compare


def new_worker(offline):
    from app.core import ai_runs
    from app.modules.documents import compare_check
    from app.modules.documents.parsing import split_chunks

    ai_runs.record = lambda **kwargs: None

    def material(doc):
        return dict(id=doc["id"], title=doc["title"], start=date.fromisoformat(doc["effective_from"]), end=None,
                    rooms=doc["rooms"], chunks=[(c.index, c.content) for c in split_chunks(doc["body"])])

    def compare(new, others):
        others = [material(d) for d in sorted(others, key=lambda d: d["effective_from"], reverse=True) if overlap(new, d)]
        new, stats = material(new), {}  # stats에는 코드 검사가 버린 답(dropped)도 남는다
        if offline:
            payloads, _, skipped = compare_check.prepare(new, others)
            return dict(found=[], stats=dict(calls=len(payloads), skipped=skipped, chars=[len(dumps(p)) for p in payloads]))
        started = monotonic()
        try:
            found, _ = compare_check.extract(new, others, stats=stats)
        except (ImportError, NameError, AttributeError):
            raise
        except Exception as error:
            return dict(found=[], error=failure(error), stats=stats, seconds=round(monotonic() - started, 2))
        return dict(found=found, stats=stats, seconds=round(monotonic() - started, 2))

    return compare


def tasks(results, rooms):
    """한 원에 차례로 올렸을 때 사람에게 가는 할 일. 앱이 쓰는 합치기 규칙(place)을 그대로 쓴다."""
    from app.modules.documents.compare_jobs import place, rooms_to_choose

    rows, made = [], []
    for doc, result in results:
        if result.get("error"):
            made.append(dict(doc=doc, kind="retry", who="director"))
        for item in result["found"]:
            facts = [dict(e, side=side) for side in ("new", "old") for e in item[side]]
            row, fresh = place(facts, rows)
            if row:
                row["facts"] = [*row["facts"], *fresh]
                continue
            rows.insert(0, dict(facts=facts, choice=None))
            docs = list(dict.fromkeys(f["document_id"] for f in facts))
            who = "teacher" if rooms_to_choose(item, [dict(room_ids=rooms[d]) for d in docs]) else "director"
            made.append(dict(doc=doc, kind="choose", who=who, what=item["what"], closed=item["closed"], docs=docs,
                             **{side: [e["value"] for e in item[side]] for side in ("new", "old")},
                             quotes={side: [e["quote"] for e in item[side]] for side in ("new", "old")}))
    return made


def worker(version, offline, jobs):
    compare = (old_worker if version == "old" else new_worker)(offline)
    for line in sys.stdin:
        docs, first = json.loads(line)  # 올린 순서. first부터 뒤 자료를 앞 자료 전부와 맞춘다
        with ThreadPoolExecutor(jobs if version == "new" else 1) as pool:
            results = list(pool.map(lambda i: compare(docs[i], docs[:i]), range(first, len(docs))))
        named = list(zip([d["id"] for d in docs[first:]], results))
        rooms = {d["id"]: d["rooms"] for d in docs}
        made = tasks(named, rooms) if version == "new" else [
            dict(doc=doc, kind="choose", who="director", **item) for doc, result in named for item in result["found"]]
        print(MARK + dumps(dict(tasks=made, runs=[dict(doc=doc, **{k: v for k, v in r.items() if k != "found"})
                                                  for doc, r in named if len(r) > 1 or r["found"]])), flush=True)


# ── 부르고 채점하는 쪽 ──

class Side:
    def __init__(self, version, code, args):
        env = dict(os.environ, PYTHONPATH=f"{code}/apps/api:{code}", LANGSMITH_TRACING="false")
        env.setdefault("DATABASE_URL", "postgresql://none:none@127.0.0.1:1/none")
        command = [sys.executable, __file__, "--worker", version, "--jobs", str(args.jobs)]
        self.process = subprocess.Popen(command + ["--offline"] * args.offline, cwd=code, env=env, text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def ask(self, docs):
        self.process.stdin.write(dumps(docs) + "\n")  # (자료들, 처음 맞춰 볼 자리)
        self.process.stdin.flush()
        for line in self.process.stdout:
            if line.startswith(MARK):
                return json.loads(line[len(MARK):])
        raise SystemExit(f"재기 프로세스가 멈췄어요 {self.process.wait()}")


def squeeze(value):
    return "".join(value.split())


def hits(values, wanted):
    return any(squeeze(v) in squeeze(wanted) or squeeze(wanted) in squeeze(v) for v in values)


def score(case, result):
    asked, used, closed_wrong = [t for t in result["tasks"] if t["kind"] == "choose"], set(), 0
    missed = []
    for want in case["answer"]["conflicts"]:
        pairs = [(want["new"], want["old"])] if "new" in want else [want["values"], want["values"][::-1]]
        for i, task in enumerate(asked):
            if i not in used and any(hits(task["new"], a) and hits(task["old"], b) for a, b in pairs) and (
                    "docs" not in want or set(want["docs"]) <= set(task["docs"])):
                used.add(i)
                closed_wrong += task["closed"] is not None and task["closed"] != case["answer"]["closed"]
                break
        else:
            missed.append(want)
    extra = [t for i, t in enumerate(asked) if i not in used]
    failed = [t for t in result["tasks"] if t["kind"] == "retry"]
    per_doc = Counter(t["doc"] for t in extra + failed)  # 정답인 겨울방학은 빼고 센다
    return dict(missed=len(missed), false_alarm=len(extra), closed_wrong=closed_wrong, tasks=len(result["tasks"]),
                director=sum(t["who"] == "director" for t in result["tasks"]),
                teacher=sum(t["who"] == "teacher" for t in result["tasks"]), needless=len(extra) + len(failed),
                failed=len(failed), most_in_one_document=max(per_doc.values(), default=0)), missed, extra


def verdict(cases, seen, rounds):
    """PASS.md 1~5번과 PASS_long.md 1·2번. demo의 정답표 밖 쌍은 채점 담당이 원문을 보고 갈라야 해서 전부 헛걸림으로 센다."""
    def total(version, key, groups):
        return sum(m[key] for (v, case), rows in seen.items() if v == version and cases[case]["group"] in groups for m in rows)

    checks = {}
    for name, groups in (("all", {"ex3", "test", "new"}), ("new", {"new"})):
        numbers = {v: {k: total(v, k, groups) for k in ("missed", "false_alarm")} for v in ("old", "new")}
        checks[name] = dict(numbers, ok=sum(numbers["new"].values()) < sum(numbers["old"].values())
                            and numbers["new"]["missed"] <= numbers["old"]["missed"])
    if demo := seen.get(("new", "demo-all")):
        checks["demo"] = dict(vacation=[not m["missed"] for m in demo], most=[m["most_in_one_document"] for m in demo],
                              needless=[m["needless"] for m in demo], tasks=[m["tasks"] for m in demo],
                              ok=all(not m["missed"] and m["most_in_one_document"] <= 1 and m["needless"] <= 3 for m in demo))
    if any(cases[case]["group"] == "long" for _, case in seen):
        numbers = {v: {k: total(v, k, {"long"}) for k in ("missed", "false_alarm")} for v in ("old", "new")}
        checks["long"] = dict(numbers, ok=max(numbers["new"].values()) <= 1)
    checks["remeasure"] = [case for case in cases if (("new", case) in seen and ("old", case) in seen
                           and sum(m["missed"] for m in seen["new", case]) > sum(m["missed"] for m in seen["old", case]))]
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", type=Path)
    parser.add_argument("--new", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=4, help="demo에서 같이 부르는 자료 수")
    parser.add_argument("--offline", action="store_true", help="AI를 안 부르고 두 판이 뜨는지와 입력 크기만 본다")
    parser.add_argument("--worker", choices=("old", "new"))
    args = parser.parse_args()
    if args.worker:
        return worker(args.worker, args.offline, args.jobs)
    if not (args.old and args.new and args.out) or args.repeat < 1 or args.out.resolve().is_relative_to("/dev"):
        parser.error("--old --new와 새 출력 파일 --out, 1 이상의 --repeat이 필요해요")
    cases, demo = frozen()
    if args.ids:
        cases = [c for c in cases if c["id"] in args.ids]
        if len(cases) != len(set(args.ids)):
            parser.error("문항 번호 확인")
    sides, seen = {v: Side(v, getattr(args, v).resolve(), args) for v in ("old", "new")}, defaultdict(list)
    shown, errors = defaultdict(set), Counter()
    with args.out.open("x") as file:
        file.write(dumps(dict(meta=dict(freeze=[(HERE / name).read_text().split() for name in FREEZES], cases=len(cases),
                                        repeat=args.repeat, offline=args.offline))) + "\n")
        for i, case in enumerate(cases):
            docs = uploads(case, demo)
            for repeat in range(args.repeat):
                for version in (("old", "new") if (i + repeat) % 2 == 0 else ("new", "old")):
                    started = monotonic()
                    result = sides[version].ask(docs)
                    metrics, missed, extra = score(case, result)
                    seen[version, case["id"]].append(metrics)
                    shown[version, case["id"]].add(dumps([(t["kind"], t.get("new"), t.get("old")) for t in result["tasks"]]))
                    errors.update(r["error"] for r in result["runs"] if r.get("error"))
                    file.write(dumps(dict(id=case["id"], group=case["group"], version=version, repeat=repeat + 1,
                                          seconds=round(monotonic() - started, 2), metrics=metrics, missed=missed,
                                          extra=extra, output=result)) + "\n")
                    file.flush()
        groups = defaultdict(Counter)
        for (version, case), rows in seen.items():
            for name in ("all", {c["id"]: c for c in cases}[case]["group"]):
                for row in rows:
                    groups[f"{version}/{name}"].update(dict(row, observations=1))
        summary = dict(groups=groups, failures=errors, unstable=sorted(map(list, (k for k, v in shown.items() if len(v) > 1))),
                       verdict=None if args.offline else verdict({c["id"]: c for c in cases}, seen, args.repeat))
        file.write(dumps(dict(summary=summary)) + "\n")
    print("[TEST]", json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
