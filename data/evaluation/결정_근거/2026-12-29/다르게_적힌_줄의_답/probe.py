"""[TEST] S3 학부모 답: 걸린 줄이 있는 자료로 develop과 새 판의 답 초안을 번갈아 만든다. DB·서버·발송이 필요 없다.

  python probe.py --old <옛 코드> --new <새 코드> --out results.jsonl [--ids pre-01 …] [--repeat 3] [--jobs 8] [--only new] [--offline]
두 판은 패키지 이름이 같아서 판마다 다른 프로세스로 돌린다. 한 줄이 답 하나(JSONL)이고 마지막 줄이 요약이다.
채점할 사람은 옆에 생기는 .cards.csv만 읽는다: 문항·회차·질문과 두 판의 카드 글이 한 줄에 나란히 있다."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import Future, ThreadPoolExecutor
import csv
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock, Thread
from time import monotonic

HERE, MARK = Path(__file__).resolve().parent, "@@probe "
CHILD = dict(child="김하린", classroom="별빛반", age_group=4)  # 자료의 C4 반


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def frozen():
    for line in (HERE / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha256((HERE / name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"고정 파일이 달라요 {name}")
    return json.loads((HERE / "cases.json").read_text())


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
    return "bad_format" if getattr(error, "format", False) or isinstance(error, (TypeError, ValueError, KeyError)) else "other"


def material(given, version):
    """앱이 답 AI에 주는 자료 조각. 옛 판은 옛 규칙에 걸린 새 자료를 보류하고, 새 판은 걸린 줄을 앱 함수로 붙인다."""
    from app.modules.documents.parsing import DocumentMeta, ParsedDocument, split_chunks

    docs, held = given["documents"], set()
    parsed = [split_chunks(d["body"]) for d in docs]
    if version == "old":
        from app.modules.documents.conflicts import find_conflicts
        whole = [ParsedDocument(DocumentMeta(
            id=str(n), title=d["title"], doc_type=d["doc_type"], kindergarten_id="[TEST]", classroom_keys=tuple(d["rooms"]),
            effective_from=date.fromisoformat(d["effective_from"]), visibility="all", source="virtual", is_virtual=True),
            d["body"], str(n), tuple(parsed[n])) for n, d in enumerate(docs)]
        if len(docs) > 1 and find_conflicts(whole[1], [whole[0]]):
            held.add(1)
    shown = [n for n in given["given"] if n not in held] or [0]  # 새 자료가 보류면 그 자리는 앞 자료가 남는다
    rows = [dict(chunk_id=n * 10 + c.index + 1, document_id=str(n), document_title=docs[n]["title"], location=c.location or "본문",
                 effective_from=date.fromisoformat(docs[n]["effective_from"]), content=c.content, score=1.0)
            for n in shown for c in parsed[n]]
    if version == "new" and given["conflict"]:
        from app.modules.documents.compare_review import reply_lines
        facts = [dict(side=side, document_id=str(n := f["document"]), quote=f["quote"], value=f["value"], key=f["value"],
                      chunk_id=next(n * 10 + c.index + 1 for c in parsed[n] if f["quote"] in c.content))
                 for side, f in given["conflict"].items()]
        readable = {str(n) for n in range(len(docs))} - ({str(1 if given["choice"] == "new" else 0)} if given["winner_hidden"] else set())
        lines = [] if given["choice"] == "both" else reply_lines(dict(choice=given["choice"], facts=facts), readable)
        for row in rows:
            if found := [line for f, line in lines if f["document_id"] == row["document_id"] and line["text"] in row["content"]]:
                row["open_lines"] = found
    return [{k: v for k, v in row.items() if k != "document_id"} for row in rows], sorted(held)


def answer(given, version, offline):
    from agents import ask
    from agents.graphs import answer as graph

    today, log = date.fromisoformat(given["today"]), []

    class Model:
        def __init__(self, site):
            self.site = site

        def json(self, system, user):
            data = json.loads(user)
            if offline:
                quote = data["chunks"][0]["content"].splitlines()[0]
                log.append(dict(site=self.site, system=len(system), rule="## 다르게 적힌 줄" in system))
                return (dict(passed=True, issues=[]) if self.site == "답 검사" else
                        dict(text=quote, evidence=[dict(chunk_id=data["chunks"][0]["chunk_id"], quote=quote)], facts=[],
                             no_evidence=False, conflict=False, partial=False, unanswered=[]))
            started = monotonic()
            try:
                value = ask.ask(self.site, system, data, ask.NO_PERSON)
            except Exception as error:
                log.append(dict(site=self.site, seconds=round(monotonic() - started, 2), error=failure(error)))
                raise
            log.append(dict(site=self.site, seconds=round(monotonic() - started, 2), value=value))
            return value

    chunks, held = material(given, version)
    token = graph.empty_reads.set(())  # 답변 담당이 부르는 길과 같게 한다
    try:
        draft = graph.write_answer(given["question"], chunks, Model("답 쓰기"), Model("답 검사"), today=today,
                                   who=dict(role="학부모(이 요청을 낸 보호자)", today=today, **CHILD), reply_card=True)
    finally:
        graph.empty_reads.reset(token)
    return dict(card=graph.card_text(draft), draft=draft, chunks=chunks, held=held, calls=log)


def worker(version, offline, jobs):
    from app.core import ai_runs

    ai_runs.record = lambda *args, **kwargs: None
    out = Lock()

    def run(line):
        turn, given = json.loads(line)
        try:
            result = answer(given, version, offline)
        except Exception as error:
            broken = isinstance(error, (ImportError, NameError, AttributeError))  # 재는 코드가 틀린 것은 답으로 세지 않는다
            result = dict(card="", error=f"probe {type(error).__name__} {error}" if broken else failure(error), calls=[])
        with out:
            print(MARK + dumps([turn, result]), flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(run, sys.stdin))


# ── 부르고 표시하는 쪽 ──

class Side:
    def __init__(self, version, code, args):
        env = dict(os.environ, PYTHONPATH=f"{code}/apps/api:{code}", LANGSMITH_TRACING="false")
        env.setdefault("DATABASE_URL", "postgresql://none:none@127.0.0.1:1/none")
        self.process = subprocess.Popen([sys.executable, __file__, "--worker", version, "--jobs", str(args.jobs)]
                                        + ["--offline"] * args.offline, cwd=code, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.lock, self.waiting = Lock(), {}
        Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            if line.startswith(MARK):
                turn, result = json.loads(line[len(MARK):])
                self.waiting.pop(turn).set_result(result)
        for future in list(self.waiting.values()):
            future.set_exception(RuntimeError(f"재기 프로세스가 멈췄어요 {self.process.wait()}"))

    def ask(self, turn, given):
        future = self.waiting[turn] = Future()
        with self.lock:
            self.process.stdin.write(dumps([turn, given]) + "\n")
            self.process.stdin.flush()
        return future.result()


def marks(case, result):
    """읽을 순서를 정하는 표시. 판정은 채점하는 사람이 원문으로 한다."""
    text = result["card"]
    return dict(blank=not text.strip(), never=[w for w in case["answer"]["never"] if w in text],
                missing=[m for m in case["answer"]["must"] if not any(w in text for w in m)],
                failed=[c["error"] for c in result["calls"] if c.get("error")] + list(filter(None, [result.get("error")])))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", type=Path)
    parser.add_argument("--new", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=8, help="같이 도는 답의 수")
    parser.add_argument("--only", choices=("old", "new"), help="한 판만 돌린다")
    parser.add_argument("--offline", action="store_true", help="AI를 안 부르고 두 판이 뜨는지와 넘기는 자료만 본다")
    parser.add_argument("--worker", choices=("old", "new"))
    args = parser.parse_args()
    if args.worker:
        return worker(args.worker, args.offline, args.jobs)
    if not (args.old and args.new and args.out) or min(args.repeat, args.jobs) < 1 or args.out.resolve().is_relative_to("/dev"):
        parser.error("--old --new와 새 출력 파일 --out, 1 이상의 --repeat·--jobs가 필요해요")
    cases = frozen()
    if args.ids:
        cases = [c for c in cases if c["id"] in args.ids]
        if len(cases) != len(set(args.ids)):
            parser.error("문항 번호 확인")
    turns = [(i, case, repeat) for repeat in range(args.repeat) for i, case in enumerate(cases)]
    versions = [args.only] if args.only else ["old", "new"]
    print(f"[TEST] 전체 {len(turns) * len(versions)}줄 = {len(cases)}문항 × {len(versions)}판 × {args.repeat}번", flush=True)
    groups, failures, cards, done = defaultdict(Counter), Counter(), {}, Lock()
    sides = {v: Side(v, getattr(args, v).resolve(), args) for v in versions}
    with args.out.open("x") as file, ThreadPoolExecutor(args.jobs) as pool:
        file.write(dumps(dict(meta=dict(freeze=(HERE / "FREEZE.sha256").read_text().split(), lines=len(turns) * len(versions),
                                        repeat=args.repeat, offline=args.offline))) + "\n")

        def run(turn):
            """같은 문항의 두 판은 붙여서 돌고, 먼저 도는 판은 번갈아 바꾼다."""
            i, case, repeat = turn
            for version in (versions if (i + repeat) % 2 == 0 else versions[::-1]):
                started = monotonic()
                result = sides[version].ask(f"{i}-{repeat}", case["input"])
                seen = marks(case, result)
                with done:
                    file.write(dumps(dict(id=case["id"], group=case["group"], version=version, repeat=repeat + 1,
                                          seconds=round(monotonic() - started, 2), marks=seen, **result)) + "\n")
                    file.flush()
                    cards.setdefault((case["id"], repeat + 1, case["input"]["question"]), {})[version] = result["card"]
                    groups[f"{version}/{case['group']}"].update(
                        lines=1, blank=seen["blank"], never=bool(seen["never"]), missing=bool(seen["missing"]),
                        failed=bool(seen["failed"]))
                    failures.update(seen["failed"])

        list(pool.map(run, turns))
        with args.out.with_suffix(".cards.csv").open("x", newline="", encoding="utf-8-sig") as table:
            writer = csv.writer(table)
            writer.writerow(("문항", "회차", "질문", "옛 판", "새 판"))
            writer.writerows((*key, shown.get("old"), shown.get("new")) for key, shown in sorted(cards.items()))
        summary = dict(groups=dict(sorted(groups.items())), failures=failures)
        file.write(dumps(dict(summary=summary)) + "\n")
    print("[TEST]", json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
