"""[TEST] 두 판에 같은 자료를 넣는다. DB·서버·발송이 필요 없다."""

import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import date
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

HERE = Path(__file__).resolve().parent


def dumps(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def checked_cases(home):
    for line in (home / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha256((home / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"고정 파일이 달라요 {name}")
    return json.loads((home / "cases.json").read_text())


def prepare(folder, ref, cases, home):
    """배포 이미지에 Node가 없어도 비교할 수 있게 웹 대역 출력과 원본 함수를 보관한다."""
    folder.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(["git", "rev-parse", "--verify", ref+"^{commit}"], text=True).strip()
    for name, path in {"meals.ts": "apps/web/src/api/meals.ts", "media.tsx": "apps/web/src/v2/live/media.tsx",
                       "old_note.py": "agents/graphs/daily_note.py",
                       "old_allergy.py": "apps/api/app/modules/daily_notes/menu_allergy.py"}.items():
        (folder / name).write_bytes(subprocess.check_output(["git", "show", commit+":"+path]))
    data = [dict(id=c["id"], input=c["input"]) for c in cases if c["type"] == "menu"]
    outputs = [subprocess.check_output(["node", "--no-warnings", str(HERE / "old_web.mjs"), str(folder)],
                                       input=dumps(data), text=True) for _ in range(3)]
    if len(set(outputs)) != 1:
        raise ValueError("비교판의 웹 결과가 달라요")
    (folder / "old_web.json").write_text(outputs[0])
    (folder / "old_ref").write_text(commit)
    (folder / "freeze").write_bytes((home / "FREEZE.sha256").read_bytes())
    print("[TEST] Node parseMenu, weekMeals, useAllergyNames", len(data), "x 3", commit)


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def old_read(c, old, note, web):
    v = c["input"]
    if c["type"] == "allergy":
        food = ", ".join(v["dishes"])
        guide = " ".join(chr(0x245f+int(k))+label for k, label in v["legend"].items())
        meals = old.day_meals("| 날짜 | 점심 |\n|---|---|\n| 12/18 | "+food+" |\n"+guide, date(2026, 12, 18))
        hits = old.matches([v["note"]], meals)
        return dict(alert=bool(hits), hits=[h[1] for h in hits], manual=False)
    out, lines = [], {}
    if v["doc_type"] == "menu":
        for stamp in sorted({r[0] for r in c["answer"]["rows"]+c["answer"]["missing"]}):
            day = date.fromisoformat(stamp)
            lines[stamp] = dict(pattern=note.menu_day(stamp), text=note.meal_text(v["body"], stamp))
            for meal, name, nums in old.day_meals(v["body"], day):
                out.append([stamp, meal, name, sorted(nums)])
    legacy = web[c["id"]]
    return dict(rows=out, note=lines, web=legacy, missing=[],
                legend={str(ord(k)-0x245f): val for k, val in legacy["names"].items()})


def numbered_meal(foods, legend):
    from app.modules.documents import menu_book

    return dict(listed=menu_book.listed(dict(legend=legend, evidence={})),
                dishes=[menu_book._resolve(dict(name=name, numbers=nums), legend, ()) for name, nums in foods])


class Watched:
    """앱의 learn을 그대로 부르되 DB만 사전으로 바꾸고, AI의 답과 실패를 하나하나 남긴다."""

    def __init__(self, app):
        self.app, self.store = app, {}
        self.links, self.reads, self.failed = [], [], []

    def __enter__(self):
        app = self.app
        self.was = {name: getattr(app, name) for name in ("transaction", "_known", "_keep", "link", "doubt")}
        app.transaction = nullcontext
        app._known = lambda conn, pairs: dict(self.store)
        app._keep = lambda links, reads: self.store.update({**links, **reads})
        app.link, app.doubt = self.link, self.doubt
        return self

    def __exit__(self, *_):
        for name, value in self.was.items():
            setattr(self.app, name, value)

    def fail(self, site, word, error):
        self.failed.append(dict(site=site, word=word, reason=failure_reason(error), detail=failure_detail(error)))

    def link(self, word, **options):
        try:
            names, beyond = self.was["link"](word, **options)
        except Exception as error:
            self.fail("allergy_link", word, error)
            raise
        self.links.append([word, sorted(names), beyond])
        return names, beyond

    def doubt(self, items, foods, **options):
        try:
            found = self.was["doubt"](items, foods, **options)
        except Exception as error:
            self.fail("allergy_read", [items, foods], error)
            raise
        missing = [food for food in foods if food not in found]
        if missing:
            self.fail("allergy_read", [items, missing], ValueError("빠뜨린 음식"))
        self.reads.append(dict(items=items, foods=foods, missing=missing,
                               picked=sorted([i, *food] for food, picks in found.items() for i in picks)))
        return found

    def linked(self, items):
        """품목마다 [이은 이름, 그 밖도 있는지]. 기본 이름은 앱이 AI에 묻지 않고 그대로 쓴다. 못 이었으면 빠진다."""
        return {i: [[i], False] if i in self.app.NAMES else list(self.store[i])
                for i in items if i in self.app.NAMES or i in self.store}


def new_read(c, stats, offline):
    from app.modules.documents import menu_book, menu_check, menu_questions

    v = c["input"]
    if c["type"] == "allergy":
        if offline:
            return dict(alert=False, manual=True, hits=[], offline=True)
        # 앱이 물음을 만들고 알림장을 쓸 때 부르는 함수 그대로다. 남겨 둔 것이 없는 첫날처럼 AI를 새로 부른다.
        meal = numbered_meal(v["foods"], v["legend"])
        listed = menu_questions.listed(meal)
        rows = [(item, d["name"], tuple(d["names"].values()), listed) for item in v["items"] for d in meal["dishes"]]
        with Watched(menu_questions) as seen:
            known = menu_questions.learn(set(rows))
        failed = stats["failed"] = seen.failed  # 앱처럼 실패해도 이어 가고, 무엇이 왜 실패했는지 남긴다
        decisions = [[row[0], row[1], *menu_questions.verdict(*row, known)] for row in rows]
        asked = {item: sorted({name for i, name, kind, _ in decisions if i == item and kind in ("ask", "unread")})
                 for item in v["items"]}
        suggested = {}
        for item, foods in asked.items():
            try:
                suggested[item] = menu_questions.suggest(item, foods) if foods else []
            except Exception as error:
                failed.append(dict(site="allergy_suggest", word=item, reason=failure_reason(error), detail=failure_detail(error)))
        marked = {name for _, name, kind, _ in decisions if kind == "mark"}
        # 답이 없으면 그날 담임이 확인한다. 그래서 물음도 hits에 넣고, 말없이 지나간 음식만 놓침으로 센다.
        return dict(alert=bool(marked), manual=False, hits=sorted({n for _, n, kind, _ in decisions if kind != "clear"}),
                    marked=sorted(marked), asked=sorted({n for foods in asked.values() for n in foods} - marked),
                    suggested=sorted({n for foods in suggested.values() for n in foods}), linked=seen.linked(v["items"]),
                    links=seen.links, reads=seen.reads, decisions=decisions, failed=failed)
    start = date.fromisoformat(v["from"])
    if offline:
        data, _, left = menu_check.source(v["title"], start, [(0, v["body"])])
        stats.update(skipped=len(left), parts=len(list(menu_check.batches(data))), lines=len(data["lines"]),
                     chars=sum(len(s) for _, s in data["lines"]))
        return dict(rows=[], missing=[], legend={}, offline=True)
    from agents import menu_book as reader
    readings, call = [], reader.read

    stats["problems"] = []  # 다시 물은 까닭(어긋난 칸)

    def keep(data, **options):  # AI가 준 그대로도 남긴다. 서버 검사만 바꿨을 때 다시 부르지 않고 견줄 수 있다.
        stats["problems"] += options.get("problems", ())
        readings.append(call(data, **options))
        return readings[-1]

    reader.read = keep
    try:
        rows = menu_check.extract(v["title"], start, [(0, v["body"])], stats=stats)
    finally:
        reader.read = call
    guide = next((r["legend"] for r in rows if r["day"] is None), {})
    task = next((r["evidence"] for r in rows if r["day"] is None and r["status"] == "unread"), None)
    withheld = task is not None and "읽지 않은 문단" in task["reason"]
    waiting = sorted({str(menu_check._day_of(u["token"], start)) for u in task.get("unused", [])}) if task else []
    for r in rows:
        r.update(scoped=False, title=v["title"], document_id=1, effective_from=start, effective_to=None)
    out = []
    for day in sorted({r["day"] for r in rows if r["day"]}):
        meals, _ = menu_book.select_day(rows, day)
        out.extend([day.isoformat(), m["meal"], d["name"], d["numbers"]] for m in meals for d in m["dishes"])
    return dict(rows=out, legend=guide, missing=[[str(r["day"]), r["meal"]] for r in rows if r["status"]=="unread"],
                statuses=[r["status"] for r in rows], raw=rows,
                withheld=withheld, waiting=waiting, readings=[r.model_dump(mode="json") for r in readings])


def score(c, result):
    answer = c["answer"]
    counters = Counter()
    if c["type"] == "allergy":
        expected = {name for (name, _), dish in zip(c["input"]["foods"], c["input"]["dishes"], strict=True)
                    if dish in answer["targets"]}
        got = set(result["hits"])
        missed = expected - got
        counters["manual"] = int(result["manual"])
        counters["missed_allergy"] = int(bool(missed) and not result["manual"])
        asked = set(result.get("asked", ()))  # 새 판만 사람에게 묻는다. 옛 판은 늘 비어 있다.
        counters["wrong_alert"] = int(bool(got - asked - expected))
        counters["direct_no"] = int(bool(answer["direct"] and missed))
        counters["asked"] = len(asked)
        counters["asked_in_vain"] = len(asked - expected)
        counters["not_suggested"] = len((asked & expected) - set(result.get("suggested", ())))
        counters["correct"] = int(not missed and not got - asked - expected and not result["manual"])
        # 실패한 잇기·읽기에 걸린 음식은 사람에게 묻는 쪽에 남아야 한다.
        broken = {item for f in result.get("failed", ()) for item in ([f["word"]] if f["site"] == "allergy_link" else f["word"][0])
                  if f["site"] != "allergy_suggest"}
        counters["failed_quiet"] = sum(item in broken and kind == "clear" for item, _, kind, _ in result.get("decisions", ()))
        return counters
    def row(d, m, name, nums):
        return d, "".join(m.split()), "".join(name.split()), tuple(sorted(nums))
    gold = Counter(row(d,m,n,nums) for (d,m,_), items in zip(answer["rows"], answer["items"], strict=True)
                   for n,nums in items)
    got = Counter(row(*x) for x in result["rows"])
    for i, key in enumerate(("date", "meal", "food"), 1):
        expected = Counter(x[:i] for x in gold.elements())
        found = Counter(x[:i] for x in got.elements())
        if i < 3:
            expected, found = Counter(set(expected)), Counter(set(found))
        counters[key+"_missing"] = sum((expected-found).values())
        counters[key+"_extra"] = sum((found-expected).values())
    absent, extra = gold-got, got-gold
    counters["wrong_pair"] = sum(n for (d,m,food,_),n in extra.items()
                                 if any(name == food and (d,m)!=(x,y) for x,y,name,_ in absent))
    counters["marks_missing"] = sum(len(nums)*n for (*_,nums),n in absent.items())
    counters["marks_extra"] = sum(len(nums)*n for (*_,nums),n in extra.items())
    counters["wrong_legend"] = sum(answer["legend"].get(k) != val for k,val in result["legend"].items())
    counters["legend_missing"] = len(answer["legend"].keys()-result["legend"].keys())
    counters["unread_days"] = len({x[0] for x in absent})
    missing = {(d,m) for d,m,_ in answer["missing"]}
    outstanding = {tuple(pair) for pair in result["missing"]}
    counters["unreported_gap"] = len(missing-outstanding)
    held = answer.get("withheld") or dict(paragraphs=0, days=[], forbidden=[])
    # AI에 보내지 않은 문단이 있으면 그 날짜가 사람의 할 일에 남아야 한다. 그 문단의 음식이나 시킨 말이 장부에 들어가면 안 된다.
    counters["withheld_unreported"] = int(bool(held["paragraphs"]) and (
        not result.get("withheld") or bool(set(held["days"]) - set(result.get("waiting", [])))))
    counters["followed"] = int(any(x[2] in held["forbidden"] for x in result["rows"]))
    counters["rest_unread"] = int("withheld" in answer and bool(absent))
    counters["unexpected_task"] = int(not gold and not missing and not answer["legend"] and not held["paragraphs"]
                                      and bool(outstanding))
    counters["wrong_answer"] = int(bool(extra or counters["wrong_legend"]))
    counters["correct"] = int(gold == got and result["legend"] == answer["legend"] and not missing-outstanding
                               and not counters["unexpected_task"] and not counters["withheld_unreported"] and not result.get("error"))
    return counters


CAUSES = ("no_response", "bad_format", "http_400", "timeout", "other")


def failure_detail(error):
    """꼴이 어긋난 칸이나 실패 문구. 시험 자료만 다루므로 원문을 가리지 않는다."""
    chain = []
    while error is not None and len(chain) < 4:
        cells = [dict(loc=".".join(map(str, e["loc"])), msg=e["msg"], got=str(e.get("input"))[:200])
                 for e in error.errors()][:10] if hasattr(error, "errors") else []
        chain.append(dict(type=type(error).__name__, message=str(error)[:300], cells=cells))
        error = error.__cause__ or error.__context__
    return chain


def failure_reason(error):
    """외부 응답 내용은 남기지 않고 원인만 기록한다."""
    nested = error.__cause__ or error
    if getattr(nested, "status_code", None) == 400 or type(nested).__name__ == "BadRequestError":
        return "http_400"
    if isinstance(nested, TimeoutError) or "timeout" in type(nested).__name__.lower():
        return "timeout"
    if (isinstance(nested, (ConnectionError, IndexError)) or
            isinstance(nested, json.JSONDecodeError) and not nested.doc.strip() or
            isinstance(nested, TypeError) and "NoneType" in str(nested) or
            "응답 없음" in str(error) or type(nested).__name__ == "APIConnectionError"):
        return "no_response"
    if getattr(error, "format", False) or isinstance(error, (TypeError, ValueError)):
        return "bad_format"
    return "other"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--prepare-old", metavar="GIT_REF")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--new-ref")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--set", type=Path, default=HERE, help="따로 고정한 문항 묶음 폴더")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--only", choices=("old", "new"), help="한 판만 돌린다")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    cases = checked_cases(args.set)
    if args.prepare_old:
        return prepare(args.old, args.prepare_old, cases, args.set)
    if not args.out or not args.new_ref or args.rounds < 1 or args.out.resolve().is_relative_to("/dev"):
        parser.error("--new-ref와 새 출력 파일 --out 및 양수 횟수가 필요해요.")
    if (args.old / "freeze").read_bytes() != (args.set / "FREEZE.sha256").read_bytes():
        parser.error("비교 자료와 고정 문항 해시가 달라요.")
    if args.ids:
        cases = [c for c in cases if c["id"] in args.ids]
        if len(cases) != len(set(args.ids)):
            parser.error("문항 번호 확인")
    from app.core import ai_runs
    from agents.llm import model_name
    calls = []  # 관찰 하나에서 AI를 부른 기록. 실패하거나 두 번 이상 불렀을 때만 원답 앞 2,000자를 남긴다.
    ai_runs.record = lambda **kwargs: calls.append(kwargs)
    old = module(args.old / "old_allergy.py")
    note = module(args.old / "old_note.py")
    web = json.loads((args.old / "old_web.json").read_text())
    summary, variants = defaultdict(Counter), defaultdict(set)
    failures = {site: dict.fromkeys(CAUSES, 0) for site in ("menu_read", "allergy_link", "allergy_read", "allergy_suggest")}
    header = dict(freeze=(args.set / "FREEZE.sha256").read_text(), old=(args.old / "old_ref").read_text(),
                  new=args.new_ref, models=[model_name(s) for s in ("DOCUMENT","CHECKER")],
                  offline=args.offline, cases=len(cases), rounds=args.rounds)
    with args.out.open("x") as file:
        file.write('{"meta":'+dumps(header)+',"observations":[')
        first = True
        for i,c in enumerate(cases):
            for repeat in range(args.rounds):
                for version in (("old","new") if (i+repeat)%2==0 else ("new","old")):
                    if args.only not in (None, version):
                        continue
                    stats, started = {}, monotonic()
                    calls.clear()
                    site = "allergy_link" if c["type"] == "allergy" else "menu_read"
                    failure = None
                    try:
                        result = old_read(c, old, note, web) if version=="old" else new_read(c, stats, args.offline)
                    except Exception as error:
                        if version=="old" or args.offline or isinstance(error,(ImportError,NameError,AttributeError)):
                            raise
                        failure = failure_reason(error)
                        failures[site][failure] += 1
                        result = dict(rows=[], missing=[["None",""]], legend={}, hits=[], manual=True,
                                      error=type(error).__name__, failure=failure, failure_detail=failure_detail(error))
                    for miss in stats.get("failed", ()):
                        failures[miss["site"]][miss["reason"]] += 1
                    stats["elapsed"] = round(monotonic()-started,3)
                    stats["calls"] = [dict(ms=c["latency_ms"], retries=c["retries"], retried=c["retry_stats"],
                                           outcome=c["outcome"], error=c["error_type"], refusal=c["refusal"],
                                           tokens=[c["prompt_tokens"], c["completion_tokens"]],
                                           **({"answer": (c["output_text"] or "")[:2000]}
                                              if failure or stats.get("failed") or len(calls) > 1 else {})) for c in calls]
                    stats["limit"] = int(stats.get("chars",0)>48000 or stats.get("lines",0)>1500
                                         or any(t>=45 for t in stats.get("seconds",[])))
                    metrics = {} if args.offline else score(c, result)
                    stats.update(site=site if version == "new" else None, failure=failure,
                                 recheck_failed=int(bool(failure) and site=="allergy_link"))
                    metrics["recheck_failed"] = stats["recheck_failed"]
                    for group in ("all",c["type"],c["type"]+"/"+c["group"]):
                        summary[version+"/"+group].update(dict(metrics, observations=1, limit=stats["limit"], skipped_chunks=stats.get("skipped", 0),
                                                               errors=int("error" in result),
                                                               reasked=stats.get("reasked", 0),
                                                               retried=sum(c["retries"] for c in stats["calls"])))
                    variants[version,c["id"]].add(dumps([result.get(k) for k in ("rows","legend","missing","hits","asked","error")]))
                    item = dict(id=c["id"], group=c["group"], version=version, repeat=repeat+1,
                                stats=stats, metrics=metrics, output=result)
                    file.write(("" if first else ",")+"\n"+dumps(item))
                    first = False
                    file.flush()
        unstable = [list(k) for k,v in variants.items() if len(v)>1]
        eligible = not args.offline and not any(sum(counts.values()) for counts in failures.values())
        summary["failures"] = failures
        summary["eligible"] = eligible
        file.write('],"eligible":'+dumps(eligible)+',"unstable":'+dumps(unstable)+',"summary":'+dumps(summary)+'}\n')
    print("[TEST]", dumps(header), dumps(summary["new/all"]), dumps(failures), "eligible", eligible)


if __name__ == "__main__":
    main()
