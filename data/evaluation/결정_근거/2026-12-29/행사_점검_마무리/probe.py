"""[TEST] L2나 원본 수집기. 채점하지 않는다. 문항/합격선/시연 정답표는 고치거나 읽지 않는다.

python probe.py --old <측정 때 develop> --new <L2나> --out raw.jsonl --repeat 3
--offline은 가짜 AI로 입출력 연결만 확인한다. 실제 앱 함수의 연결만 확인하며 채점하지 않는다.
"""
import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
CASES = HERE if (HERE / "cases.json").exists() else HERE.parent / "L2"
MARK = "@@l2b "


def dump(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def failure(error):
    cause = error.__cause__ or error
    if isinstance(error, (ImportError, NotImplementedError)):
        return "pending"
    if isinstance(cause, TimeoutError) or "timeout" in type(cause).__name__.lower():
        return "timeout"
    if getattr(cause, "status_code", None):
        return f"http_{cause.status_code}"
    if isinstance(cause, ConnectionError) or "connection" in type(cause).__name__.lower():
        return "no_response"
    return "bad_format" if getattr(error, "format", False) or isinstance(error, (ValueError, TypeError, KeyError)) else "other"


class Offline:
    def json(self, system, user):
        data = json.loads(user)
        if data.get("mode") == "check":
            return dict(answer=True)
        if data.get("mode") == "write":
            return dict(text=f"{data['name']}: {data['before']}이 아니라 {data['after']}이에요.")
        return dict(events=[], event_dates=[], other_dates=[], not_dates=[ref[0] for ref in data.get("date_refs", [])])


def read_old(given):
    from app.core.calendar import affects_calendar, _dates
    from app.modules.documents.ingest import event_calendar
    from app.modules.consultations.event_checks import compare_calendar
    from app.modules.documents.parsing import DocumentMeta, ParsedDocument, split_chunks
    start = date.fromisoformat(given["effective_from"])
    meta = DocumentMeta(id="[TEST] doc", title=given["title"], doc_type=given["doc_type"], kindergarten_id="[TEST]",
                        classroom_keys=tuple(given["rooms"]), effective_from=start, visibility="all", source="uploaded", is_virtual=True)
    parsed = ParsedDocument(meta, given["body"], sha256(given["body"].encode()).hexdigest(), tuple(split_chunks(given["body"])))
    rows = [dict(title=f.label, date=first, end_date=last, kind=None, closed=None) for f, first, last in _dates(parsed)] if affects_calendar(meta.doc_type) else []
    sources = [dict(document_id=meta.id, chunk_id=i, source=meta.doc_type, document_title=meta.title,
                    effective_from=start, location=part.location, content=part.content) for i, part in enumerate(parsed.chunks)]
    checks = event_calendar(sources, meta.id, start) if affects_calendar(meta.doc_type) else {}
    todo = sum(not parts or bool(compare_calendar(parts, key, start)["conflicts"]) for key, parts in checks.items())
    return dict(rows=rows, todo=todo)


def answer_material(given, version):
    from app.modules.documents.parsing import DocumentMeta, ParsedDocument, split_chunks
    docs = given['documents']
    parsed = [tuple(split_chunks(doc['body'])) for doc in docs]
    shown, held = list(range(len(docs))), []
    if version == 'old':
        from app.modules.documents.conflicts import find_conflicts
        whole = [ParsedDocument(DocumentMeta(id=str(n), title=d['title'], doc_type=d['doc_type'], kindergarten_id='[TEST]',
                    classroom_keys=tuple(d['rooms']), effective_from=date.fromisoformat(d['effective_from']), visibility='all',
                    source='virtual', is_virtual=True), d['body'], str(n), parsed[n]) for n,d in enumerate(docs)]
        if len(whole) > 1 and find_conflicts(whole[1], [whole[0]]):
            shown.remove(1)
            held.append(1)
    rows = [dict(chunk_id=n*100+c.index+1, document_id=str(n), document_title=docs[n]['title'], location=c.location or '본문',
                 effective_from=date.fromisoformat(docs[n]['effective_from']), content=c.content, score=1.0)
            for n in shown for c in parsed[n]]
    if version == 'new':
        from app.modules.documents.compare_review import reply_lines
        state = given.get('state', {})
        for name, first, last in state.get('checking', state.get('chosen', [])):
            facts = []
            for side, day in (('old', first), ('new', last)):
                d = date.fromisoformat(day)
                tokens = (day, f'{d.month}/{d.day}', f'{d.month}월 {d.day}일')
                n,c,line = next((n,c,line) for n,parts in enumerate(parsed) for c in parts for line in c.content.splitlines()
                                if any(token in line for token in tokens))
                value = next(token for token in tokens if token in line)
                facts.append(dict(side=side, document_id=str(n), chunk=c.index, line=c.content.splitlines().index(line)+1,
                                  chunk_id=n*100+c.index+1, quote=line, value=value, key=day))
            for fact, mark in reply_lines(dict(choice='old' if 'chosen' in state else None, facts=facts), set(map(str, shown))):
                for row in rows:
                    if row['document_id'] == fact['document_id'] and mark['text'] in row['content']:
                        row.setdefault('open_lines', []).append(mark)
    return rows, held


def answer(given, version, offline):
    from agents.ask import About, Door
    from agents.graphs import answer as graph
    chunks, held = answer_material(given, version)
    class Model:
        def __init__(self, site): self.site = site
        def json(self, system, user):
            data = json.loads(user)
            if self.site == '답 검사': return dict(passed=True, issues=[])
            chunk = data['chunks'][0]
            quote = chunk['content'].splitlines()[0]
            return dict(text=quote, evidence=[dict(chunk_id=chunk['chunk_id'], quote=quote)], facts=[],
                        no_evidence=False, conflict=False, partial=False, answerable=True, unanswered=[])
    today = date.fromisoformat(given['today'])
    models = {site: Door(site, About(), model=Model(site) if offline else None) for site in ('답 쓰기','답 검사')}
    token = graph.empty_reads.set(())
    try:
        draft = graph.write_answer(given['question'], chunks, models['답 쓰기'], models['답 검사'], today=today,
                who=dict(role='학부모(이 요청을 낸 보호자)', today=today, child='[TEST] 아이',classroom='[TEST] 반',age_group=4), reply_card=True)
    finally:
        graph.empty_reads.reset(token)
    return dict(text=graph.card_text(draft), draft=draft, chunks=chunks, held=held)


def collect(case, version, offline):
    from app.core import ai_runs
    ai_runs.record = lambda **kwargs: None
    given, kind = case["input"], case["type"]
    if kind == "correction":
        from app.modules.documents import reply_service as reply
        if version == "new":
            stats = {}
            options = dict(writer=Offline(), checker=Offline()) if offline else {}
            text = reply.correction_text(given["what"], given["before"], given["after"], stats=stats, **options)
            return dict(text=text, stats=stats)
        from app.modules.orchestration.interfaces import WorkItem
        event = SimpleNamespace(request_type=None, scope=SimpleNamespace(guardian_id=None), source_kind="event_check")
        # 같은 앞뒤 입력을 옛 함수가 받던 schedule_read 모양으로만 옮긴다. 일정표 우선 여부는 옛 함수가 정한다.
        facts = [dict(id=i, source=source, date=given[value], weekday="")
                 for i, source, value in ((1, "notice", "before"), (2, "schedule", "after"))]
        result = reply._correction(event, WorkItem(1, "correction"), [dict(facts=facts, conflicts=[dict(ids=[1, 2])])])
        return dict(text=result.cards[0].payload["text"] if result.cards else "", stats={})
    if kind == "read":
        if version == "old":
            return read_old(given)
        from app.modules.documents import event_extract
        from app.modules.documents.parsing import split_chunks
        from agents import event_book
        stats, failures = {}, []
        original = event_book.read
        def measured(*args, **kwargs):
            try:
                answer = original(*args, **kwargs)
            except Exception as error:
                failures.append(dict(stage="read", kind=failure(error)))
                raise
            if answer[2]:
                failures.append(dict(stage="read", kind="bad_format"))
            return answer
        event_book.read = measured
        try:
            rows = event_extract.extract(given["title"], date.fromisoformat(given["effective_from"]),
                                         [(part.index, part.content) for part in split_chunks(given["body"])],
                                         rooms=given["rooms"], model=Offline() if offline else None, stats=stats)
            return dict(rows=rows, todo=sum(row["status"] == "unread" for row in rows), stats=stats, failures=failures)
        finally:
            stats["failures"] = failures
            event_book.read = original
    return answer(given, version, offline)


def worker(args):
    for line in sys.stdin:
        case = json.loads(line)
        started, raw = monotonic(), []
        from agents.ask import Door
        original = Door.json
        def record(self, system, user):
            try:
                value = original(self, system, user)
                raw.append(dict(site=self.site, value=value))
                return value
            except Exception as error:
                raw.append(dict(site=self.site, error=failure(error)))
                raise
        Door.json = record
        try:
            result = dict(output=collect(case, args.worker, args.offline))
        except Exception as error:
            result = dict(error=failure(error), error_type=type(error).__name__)
        finally:
            Door.json = original
        result["raw"] = raw
        from agents.llm import model_name
        print(MARK + dump(dict(result, seconds=round(monotonic()-started, 3),
                               models=dict(writer=model_name("DOCUMENT"), checker=model_name("CHECKER")))), flush=True)


class Worker:
    def __init__(self, code, version, offline):
        code = Path(code).resolve()
        env = dict(os.environ, PYTHONPATH=f"{code / 'apps/api'}:{code}", DATA_BACKEND="mock",
                   JWT_SECRET="testtesttesttesttesttesttesttesttest", LANGSMITH_TRACING="false", OPENBLAS_NUM_THREADS="1")
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", version] + (["--offline"] if offline else [])
        self.process = subprocess.Popen(command, cwd=code, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def ask(self, case):
        self.process.stdin.write(dump({k: v for k, v in case.items() if k != "answer"}) + "\n")
        self.process.stdin.flush()
        for line in self.process.stdout:
            if line.startswith(MARK):
                return json.loads(line[len(MARK):])
        raise RuntimeError("재기 프로세스가 끝났어요")

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)


def main(args):
    for line in (CASES / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha256((CASES / name).read_bytes()).hexdigest() != digest:
            raise SystemExit("얼린 문항/합격선이 달라요")
    cases = [c for c in json.loads((CASES / "cases.json").read_text()) if c["type"] in ("read", "correction")
             or (c["type"] == "answer" and c.get("number") == "4-1")]
    cases = [c for c in cases if (not args.ids or c["id"] in args.ids) and (not args.types or c["type"] in args.types)]
    if not cases or args.repeat < 1:
        raise SystemExit("문항과 횟수를 확인해 줘")
    workers = {v: Worker(getattr(args, v), v, args.offline) for v in ("old", "new")}
    calls, pending_paths, pending, failed_cases = Counter(), Counter(), set(), set()
    try:
        with Path(args.out).open("x") as out:
            heads = {}
            for version in workers:
                found = subprocess.run(["git", "-C", getattr(args, version), "rev-parse", "HEAD"], text=True, capture_output=True)
                heads[version] = found.stdout.strip() if found.returncode == 0 else None
            out.write(dump(dict(type="run", heads=heads, cases=[c["id"] for c in cases], repeat=args.repeat,
                                offline=args.offline, graded=False)) + "\n")
            def measure(chosen, repeat, phase):
                failed = set()
                for attempt in range(repeat):
                    for case in chosen:
                        for version in ("old", "new"):
                            result = workers[version].ask(case)
                            errors = [f["kind"] for f in result.get("output", {}).get("stats", {}).get("failures", [])]
                            if result.get("error"):
                                errors.append(result["error"])
                            for kind in errors:
                                if kind == "pending":
                                    pending_paths[version] += 1
                                    pending.add(case["id"])
                                else:
                                    calls[(version, kind)] += 1
                                    failed.add(case["id"])
                            out.write(dump(dict(id=case["id"], group=case["group"], type=case["type"], version=version,
                                                phase=phase, attempt=attempt+1, offline=args.offline, **result)) + "\n")
                            out.flush()
                return failed
            failed_cases = measure(cases, args.repeat, "initial")
            for round in range(2):
                if failed_cases:
                    measure([c for c in cases if c["id"] in failed_cases], 1, f"retry-{round+1}")
            summary = dict(type="summary", cases=len(cases), repeat=args.repeat, offline=args.offline,
                           call_failures={f"{version}:{kind}": count for (version, kind), count in calls.items()},
                           pending_paths=dict(pending_paths), pending=sorted(pending), failed_cases=sorted(failed_cases),
                           call_measurement_indeterminate=len(failed_cases) >= 4, graded=False)
            out.write(dump(summary) + "\n")
            print("[TEST] " + dump(summary))
    finally:
        for worker in workers.values():
            worker.close()
    return 2 if pending or failed_cases else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("old", "new"))
    parser.add_argument("--old")
    parser.add_argument("--new")
    parser.add_argument("--out")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--types", nargs="*", choices=("read", "correction", "answer"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.worker:
        worker(args)
    elif not (args.old and args.new and args.out):
        parser.error("--old --new --out이 필요해")
    else:
        raise SystemExit(main(args))
