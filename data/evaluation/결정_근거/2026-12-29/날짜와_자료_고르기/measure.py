"""[TEST] 질문 하나마다 격리된 두 판을 교대로 실행하고 응답을 JSONL로 남겨요."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import date

HERE = Path(__file__).resolve().parent


def evaluate_period(case, offline):
    from agents import ask, llm
    from app.core import parent_ask
    calls = []
    class Model:
        def json(self, system, user):
            data = json.loads(user)
            entry = {"stage": "review" if "lines" in data else "plan", "start": time.monotonic()-start}
            calls.append(entry)
            try:
                if offline:
                    answer = ({"yes": False} if "lines" in data else
                            {"look": [{"what": w} for w in ("photos", "meal", "supplies", "calendar", "pickup")],
                             "risk_level": "normal"})
                else:
                    answer = ask.ask("묻고 전하기 계획", system, data, ask.NO_PERSON)
                entry["response"] = answer
                return answer
            except Exception as exc:
                entry["error"] = type(exc).__name__
                cause = exc.__cause__ or exc
                entry["cause"] = type(cause).__name__
                entry["format_error"] = bool(getattr(exc,"format",False))
                entry["status"] = getattr(cause, "status_code", None)
                entry["code"] = getattr(cause, "code", None)
                raise
            finally:
                entry["end"] = time.monotonic()-start

    previous = [tuple(map(date.fromisoformat, interval)) for interval in case.get("previous", [])]
    start = time.monotonic()
    plan = parent_ask.plan(case["q"], case.get("recent", []), previous=previous,
                           today=date.fromisoformat(case["today"]), model=Model())
    elapsed = time.monotonic() - start
    snapshots = [dict(call) for call in calls]
    review = next((c for c in snapshots if c["stage"] == "review"), None)
    handoff = plan.get("source") == "rule"
    return dict(model=llm.model_name("SUPERVISOR"), plan=plan, calls=snapshots, elapsed=elapsed,
                review=review is not None,
                review_seconds=(review.get("end", elapsed)-review["start"] if review else None),
                timeout=handoff and elapsed >= parent_ask.DEADLINE - .005,
                review_timeout=bool(review and handoff and elapsed >= parent_ask.DEADLINE - .005))


def evaluate(case, offline):
    if case.get("period"):
        return evaluate_period(case,offline)
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import patch
    from agents import ask, llm
    from agents.compare import holds
    from agents.graphs.role_tools import SourceClassifier
    from agents.graphs.dispatch import _assign
    from app.modules.requests import requests, supervisor as sv
    from app.modules.orchestration import entry, staff_instructions as staff

    q, kind = case["q"], case.get("kind","inquiry")
    today = date.fromisoformat(case["today"])
    normal = dict(topic_key="other", risk_level="normal", urgency="normal", out_of_scope_kind=None,
                  risk_category=None, child_info=None, intent="ask")
    log = []

    class Model:
        def __init__(self, site):
            self.site = site

        def json(self, system, user):
            data = json.loads(user)
            start = time.monotonic()
            if offline:
                result = ({"yes":False} if "lines" in data else dict(normal, jobs=["inquiry"], items=[
                    dict(normal, quote=q, work_type=kind)], care_sources=[]))
            else:
                try:
                    result = ask.ask(self.site, system, data, ask.NO_PERSON)
                except Exception as exc:
                    log.append(dict(site=self.site, error=type(exc).__name__,
                                    stage="review" if "lines" in data else "plan",
                                    cause=type(exc.__cause__ or exc).__name__, format_error=bool(getattr(exc, "format", False)),
                                    status=getattr(exc.__cause__, "status_code", None),
                                    code=getattr(exc.__cause__, "code", None)))
                    raise
            log.append(dict(site=self.site, stage="review" if "lines" in data else "plan", seconds=round(time.monotonic()-start,3), result=result))
            return result

    result = {"model":llm.model_name("SUPERVISOR"), "calls":log}
    prior = case.get("dialogue",case.get("recent",[]))
    msgs=[dict(id=i+1,sender_role="parent" if i%2==0 else "teacher", body=s) for i,s in enumerate(prior)]
    msgs.append(dict(id=len(msgs)+1,sender_role="parent",body=q))
    body=sv.Dialogue(msgs,divided=len(prior))
    raw=sv.SupervisorModel(Model("분류"), [], target=dict(child_id="test-child",child_name="보람"))
    run=object.__new__(entry._Run)
    run.event,run.plan,run.body=SimpleNamespace(request_type=kind),{},body
    planner=SourceClassifier(run,kind,today)
    received=date.fromisoformat(case.get("received", str(today)))
    if hasattr(planner, "received"):
        planner.received=received
    with patch.object(entry.audit,"incident_run",lambda *_:nullcontext()), patch.object(sv,"request_model",lambda _:raw):
        p=sv.classify_request(kind,sv.safe_body(body),planner,received,dict(role="보호자",today=today))
    fields, pieces=requests.mixed_items(kind,body,p)
    if not pieces:
        if fields["urgency"]=="urgent":
            p=dict(p,urgency="urgent")
        if any(isinstance(i,dict) and i.get("work_type")!=kind for i in p.get("items") or []):
            p=dict(p,items=[])
        fields,pieces=sv.classify_items(kind,body,SimpleNamespace(json=lambda *_:p))
    result.update(fields=fields, pieces=[dict(job=j,quote=body[slice(*span)],fields=f,
                  stopped=bool((h:=holds.classification(f)) and h.skip_worker)) for j,span,f in pieces],
                  reads=planner.sources)
    from datetime import datetime
    from uuid import UUID
    from app.core.schedule import KST
    from app.modules.orchestration.interfaces import WorkItem, Incident, Scope
    from app.modules.documents import tools, reply_service as rs
    from agents.graphs import answer, gather
    from agents.graphs.role_tools import Toolbox
    ids = [UUID(int=i) for i in range(1,6)]
    scope = Scope(ids[0],ids[1],ids[2],today,child_id=ids[3],guardian_id=ids[2])
    event = Incident(scope.org_id,ids[4],"request",ids[4],1,"inquiry",scope,"[TEST]")
    result.update(accepted=[],gathered=[],fallback=[],photos=[],unread=[],received_day=[],injected=None)
    documents = json.loads((HERE/"cases.json").read_text())["documents"]
    from datetime import timedelta
    from app.modules.documents.search import rank
    def found_docs(args):
        """같은 가상 자료를 같은 검색기로 찾는다. 벡터나 DB에 연결하지 않는다."""
        texts=documents+([case["schedule"]] if case.get("schedule") and args["doc_type"]=="schedule" else [])
        rows=[dict(chunk_id=i,document_title="원 자료",location="본문",effective_from=received,
                   content=content,vector_score=None) for i,content in enumerate(texts,1)]
        return rank(rows,args["query"],today,8)
    def as_sources(calls):
        """앱의 담당이 조회를 마친 뒤 자료 목록에 남기는 모양. 아이 기록은 그날 것이 있다고 본다."""
        rows=[]
        for tool,args in calls:
            if tool=="documents": rows+=found_docs(args)
            elif tool=="photo_activities": rows.append(dict(tool=tool,date=args["date"]))
            elif tool=="care": rows.append(dict(source="care_request",request_id="1",request_date=args["date"]))
            elif tool in tools.CHILD_TOOLS: rows.append(dict(source="daily_note" if tool=="daily_notes" else "daily_record",date=args["date"]))
            else: rows.append(dict(chunk_id=9000,doc_type="law" if tool=="law_article" else "public_data"))
        return rows
    req=dict(type="inquiry",child_id=scope.child_id,created_at=datetime.combine(received,datetime.min.time(),KST),body=q)
    class Box(tools.RequestToolbox):
        def prepare(self,calls):
            pass
        def call(self,tool,args):
            if tool=="documents":
                tools._doc_args(args,self.doc_types)
                result["gathered"].append((tool,args))
                return found_docs(args)
            if tool=="forecast":
                self._day(args,*self._forecast_days())
                result["gathered"].append((tool,args))
                return []
            if tool!="photo_activities" and tool not in tools.CHILD_TOOLS:
                return []
            last=self.today+timedelta(days=int(tool!="photo_activities"))
            if tool=="photo_activities":
                super().call(tool,args)
            days=self._days(args,last) if hasattr(self,"_days") else [self._day(args,self.today-timedelta(days=14),last)]
            result["gathered"].extend((tool,dict(date=str(day))) for day in days)
            return []
    def reads(quote, sources):
        inputs=dict(asked_on=received,care_sources=sources)
        box=Toolbox(None,event,WorkItem(1,"inquiry"),inputs)
        calls=box.reply_reads(quote)
        result["unread"].extend(getattr(box,"missed",()))
        return calls
    if "injected_date" in case:
        result["injected"]=reads(q,[dict(quote=q,tool="forecast" if case["forecast"] else "child_records",
                                          args=dict(date=case["injected_date"]))])
    token=answer.related_questions.set(tuple(prior))
    try:
        for piece in result["pieces"]:
            if piece["job"]!="inquiry" or piece["stopped"] or piece["fields"].get("by_hand"):
                continue
            part=piece["quote"]
            calls=reads(part,planner.sources)
            if piece["fields"].get("child_info"):
                # 앱의 private_reply와 같다. 고른 날이 없으면 글을 받은 날의 기록을 연다.
                private=[(t,a) for t,a in calls if t in tools.CHILD_TOOLS]
                result["received_day"].extend([] if private else [str(received)])
                result["accepted"].extend(private or [(t,dict(date=str(received))) for t in (
                    ("care",) if piece["fields"]["child_info"] in ("medication","pickup") else ("child_records","daily_notes"))])
                continue
            result["accepted"].extend(calls)
            result["fallback"].extend(rs._queries(part))
            # 이어서 찾을지는 각 판의 앱 함수가 정한다.
            sources=as_sources(calls)
            school=hasattr(rs,"_school_only") and rs._school_only(sources)
            if (school or rs._unsearched(sources)) and not offline:
                box=Box(req if school or not sources else dict(req,child_id=None),**({"photo":True} if hasattr(tools,"INQUIRY_TOOLS") else {}))
                gather.gather(part,box,Model("자료 찾기"),today=received,who=dict(role="보호자",today=today),
                              **({"found":sources} if school else {}))
            if hasattr(answer,"child_activity_question") and answer.child_activity_question(part):
                result["photos"].extend(str(d) for d in rs.answer.asked_days(part,received))
        selected=result["accepted"]+result["gathered"]
        result["photos"].extend(a["date"] for t,a in selected if t=="photo_activities")
        result["queries"]=[a["query"] for t,a in selected if t=="documents"] or result["fallback"]
        rows=[dict(chunk_id=i,document_title="원 자료",location="본문",effective_from=received,
                   content=content,vector_score=None) for i,content in enumerate(documents,1)]
        if case.get("check_search"):
            result["top_hits"]=[[c["content"] for c in rank(rows,query,today,1)] for query in result["queries"]]
        return result
    finally:
        answer.related_questions.reset(token)


def recheck_stats(row):
    checks = [c for c in row.get("calls", []) if c.get("stage") == "review"]
    failures = dict(no_response=0, invalid_format=0, http_400=0, timeout=0, other=0)
    for call in checks:
        answer = call.get("response", call.get("result"))
        if row.get("review_timeout") or "Timeout" in str(call.get("cause")):
            reason = "timeout"
        elif call.get("status") == 400:
            reason = "http_400"
        elif call.get("format_error") or (answer is not None and
               (not isinstance(answer, dict) or type(answer.get("yes")) is not bool)):
            reason = "invalid_format"
        elif answer is None:
            reason = "no_response"
        elif row.get("plan", {}).get("source") == "rule" or call.get("error"):
            reason = "other"
        else:
            continue
        failures[reason] += 1
    return dict(attempts=len(checks), failed=sum(failures.values()), **failures)


def summarize(rows):
    failed = 0
    for side in ("old", "new"):
        records = [row for row in rows if row["side"] == side]
        stats = [row.get("recheck") or recheck_stats(row) for row in records]
        total = {k:sum(s[k] for s in stats) for k in recheck_stats({})}
        failed += total["failed"]
        total["timeout_rate"] = total["timeout"]/total["attempts"] if total["attempts"] else None
        print("[TEST]", side, "recheck", json.dumps(total), flush=True)
    if failed or any(r.get("error") for r in rows):
        print("[TEST] 판정 불가. 호출 실패를 고친 뒤 다시 재세요.")
        return 1
    return 0


def worker(root, offline):
    root = Path(root).resolve()
    os.chdir(root)
    sys.path[:0] = [str(root), str(root / "apps/api")]
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["DATABASE_URL"] = "postgresql://none:none@127.0.0.1:1/none"
    from app.core import ai_runs
    ai_runs.record = lambda *a, **kw: None
    for line in sys.stdin:
        case = json.loads(line)
        try:
            data = evaluate(case, offline)
        except Exception as exc:
            import traceback
            stack = traceback.extract_tb(exc.__traceback__)
            last = stack[-1]
            data = {"error": type(exc).__name__, "error_id": case["id"],
                    "traceback": f"{Path(last.filename).name}:{last.lineno} {last.name}: {last.line}",
                    "detail": traceback.format_exception_only(type(exc), exc)[0].strip()[:240]
                              if isinstance(exc, (TypeError, ValueError, AttributeError, KeyError)) else type(exc).__name__}
            print(f"[TEST] {case['id']} {data['error']} {data['traceback']}", file=sys.stderr, flush=True)
        print(json.dumps(data, ensure_ascii=False, default=str), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--ids", nargs="+", help="공백 또는 쉼표로 구분한 문항 ID")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--offline", action="store_true", help="고정 응답만 검사해요")
    args = parser.parse_args()
    if args.repeat < 1 or args.old.resolve() == args.new.resolve():
        parser.error("서로 다른 두 판과 양의 횟수가 필요해요")
    if args.out.resolve().is_relative_to(Path("/dev")):
        parser.error("일반 결과 파일이 필요해요")
    bank = json.loads((HERE / "cases.json").read_text())
    ids = {item for group in args.ids or [] for item in group.split(",")}
    cases = [dict({"today": bank["today"]}, **c) for c in bank["cases"] if not ids or c["id"] in ids]
    if ids - {c["id"] for c in cases}:
        parser.error("없는 문항 ID")
    roots = {"old": args.old.resolve(), "new": args.new.resolve()}
    for root in roots.values():
        if not (root / "agents/ask.py").is_file() or not (root / "apps/api/app").is_dir():
            parser.error("agents와 apps/api가 든 판별 저장소 루트를 주세요")
    procs = {}
    errors = 0
    with args.out.open("x", encoding="utf-8") as out:
        try:
            for label, root in roots.items():
                procs[label] = subprocess.Popen(
                    [sys.executable, "-u", str(Path(__file__).resolve()), "--worker", str(root), str(int(args.offline))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=root,
                    env={**os.environ, "PYTHONPATH": f"{root}:{root}/apps/api", "PYTHONDONTWRITEBYTECODE": "1"})
            for n in range(args.repeat):
                for i, c in enumerate(cases):
                    for label in (("old", "new") if (n+i)%2 == 0 else ("new", "old")):
                        proc = procs[label]
                        start = time.monotonic()
                        print(json.dumps(c, ensure_ascii=False), file=proc.stdin, flush=True)
                        result = json.loads(proc.stdout.readline())
                        errors += "error" in result
                        result["recheck"] = recheck_stats(result)
                        row = dict(tag="[TEST]", id=c["id"], group=c["group"], side=label,
                                   repeat=n+1, offline=args.offline, seconds=round(time.monotonic()-start,3),
                                   q=c["q"], expected=c["expected"], **result)
                        print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
        finally:
            for proc in procs.values():
                proc.stdin.close()
                proc.stdout.close()
                if proc.wait() != 0:
                    errors += 1
    print(f"[TEST] {len(cases)} × 2 × {args.repeat} = {len(cases)*2*args.repeat}, errors={errors}")
    if summarize([json.loads(s) for s in args.out.read_text().splitlines()]) or errors:
        raise SystemExit(1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--summary"]:
        raise SystemExit(summarize([json.loads(s) for s in Path(sys.argv[2]).read_text().splitlines()]))
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], bool(int(sys.argv[3])))
    else:
        main()
