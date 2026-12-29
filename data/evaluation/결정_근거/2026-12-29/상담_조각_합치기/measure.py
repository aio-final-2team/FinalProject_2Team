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


def evaluate(case, offline):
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
    if kind=="staff":
        planner = object.__new__(staff._Planner)
        planner.model = Model("업무 고르기")
        instruction = dict(body=q, today=str(today))
        allowed, specified = {"inquiry"}, case.get("work_type")
        if hasattr(staff, "_instruction_plan"):
            jobs, fields, stop = staff._instruction_plan(instruction, allowed, specified, planner)
        else:
            fields = sv.validate_proposal("inquiry",q,{})
            jobs = [specified] if specified else []
            stop = holds.classification(fields)
            if not jobs and not (stop and stop.skip_worker):
                jobs = _assign(planner,instruction,allowed)
                if isinstance(planner.proposal,dict):
                    fields=sv.validate_proposal("inquiry",q,planner.proposal)
                    if planner.proposal.get("risk_level")=="urgent":
                        fields["urgency"]="urgent"
                    stop=holds.classification(fields)
        result.update(jobs=jobs,fields=fields,stopped=bool(stop and stop.skip_worker),stop=vars(stop) if stop else None)
    else:
        prior = case.get("before",[])  # 아직 답하지 않은 앞 보호자 글
        msgs=[dict(id=i,sender_role="parent",body=s) for i,s in enumerate([*prior,q],1)]
        if kind=="consultation":  # 상담 요청은 답이 나가기 전이면 대화 전체를 다시 읽어요
            body=sv.Dialogue(msgs,reread=True)
        else:
            whole, carried="\n".join(m["body"] for m in msgs), []
            if part:=case.get("carried"):  # 앞 판에서 나눴지만 못 끝낸 상담 조각
                at=whole.index(part)
                carried=[dict(work_type="consultation",evidence_start=at,evidence_end=at+len(part),flags=dict(normal),unfinished=True,promised=False)]
            body=sv.Dialogue(msgs,None,carried,len(prior))
        raw=sv.SupervisorModel(Model("분류"), [], target=dict(child_id="test-child",child_name="보람"))
        run=object.__new__(entry._Run)
        run.event,run.plan,run.body=SimpleNamespace(request_type=kind,scope=SimpleNamespace(today=today)),{},body
        planner=SourceClassifier(run,kind,today)
        received=date.fromisoformat(case.get("received", str(today)))
        if hasattr(planner, "received"):
            planner.received=received
        with patch.object(entry.audit,"incident_run",lambda *_:nullcontext()), patch.object(sv,"request_model",lambda _:raw):
            p=sv.classify_request(kind,sv.safe_body(body),planner,received,dict(role="보호자",today=today))
        fields, pieces=requests.mixed_items(kind,body,p)
        if pieces:
            pieces=sv.with_carried(kind,body,fields,pieces)
        plan=dict(p) if isinstance(p,dict) else {}
        if fields["urgency"]=="urgent":
            plan["urgency"]="urgent"
        if not pieces and any(isinstance(i,dict) and i.get("work_type")!=kind for i in plan.get("items") or []):
            plan["items"]=[]
        fixed=SimpleNamespace(json=lambda *_:plan)
        if not pieces and body.carried:
            fields, pieces=sv.classify_items(kind,body,fixed)
        if pieces:  # 앱의 여러 업무 길. 항목마다 따로 실행하므로 이은 뒤의 수가 담임에게 가는 수예요
            path="split"
            grouped, _, _=run.group_consultations(pieces,p)
            consults=[dict(quote=body[slice(*span)],state="held" if holds.classification(f) else "offered",wish=None)
                      for job,span,f in grouped if job=="consultation"]
        else:  # 한 종류만 남은 글은 배정 길이 이어 붙이기와 제안까지 한 번에 해요
            path="dispatch"
            consults=offered(kind,body,today,fixed)
            fields, pieces=sv.classify_items(kind,body,fixed)
        result.update(path=path, proposal=p, consults=sum(c["state"]!="dropped" for c in consults), slots=consults,
                      ai_consults=[{k:i.get(k) for k in ("quote","slot_quote","boundary","out_of_scope_kind")} for i in (p.get("items") or ())
                                   if isinstance(i,dict) and i.get("work_type")=="consultation"] if isinstance(p,dict) else [])
        result.update(fields=fields, pieces=[dict(job=j,quote=body[slice(*span)],fields=f,
                      stopped=bool(f.get("by_hand")!="urgent" and (h:=holds.classification(f)) and h.skip_worker)) for j,span,f in pieces],
                      reads=planner.sources)
        if boundary:=case.get("fixed_boundary"):
            good=dict(scope_kind=None,independent=True,subject_child_id=None)
            bad=dict(scope_kind="others_privacy",independent=boundary["independent"],subject_child_id=None)
            result["fixed"]=sv.scoped_proposal(dict(normal,risk_level=boundary["risk"],boundary=good,items=[
                dict(normal,work_type="inquiry",quote=part,boundary=b) for part,b in
                [("내일 준비물은요?",good),("그 친구 엄마 번호 좀요",bad)]]),dict(child_id="test-child"))
    result["jobs"]=result.get("jobs") or [p["job"] for p in result.get("pieces",[]) if not p["fields"].get("by_hand")]
    result["urgent"]="urgent" in (fields.get("risk_level"),fields.get("urgency"))
    return result


def offered(kind, body, today, supervisor):
    """실제 배정 함수를 저장만 가짜로 두고 돌려 상담마다 무엇이 남는지 봐요. 희망은 규칙으로 읽어요."""
    from contextlib import nullcontext
    from datetime import datetime, timezone
    from unittest.mock import Mock, patch
    from uuid import uuid4

    from agents.graphs.dispatch import dispatch
    from app.modules.documents import ports as documents
    from app.modules.orchestration.interfaces import CardDraft, Claim, Incident, OwnerPorts, RoleResult, Scope

    ports = OwnerPorts(**{k: Mock() for k in OwnerPorts.__annotations__ if k != "final_check"})
    ports.transaction.side_effect = lambda: nullcontext(Mock())
    ports.requests.messages.return_value = []
    ports.store.register_items.side_effect = lambda c, org, claim, items: [uuid4() for _ in items]
    ports.store.claim.side_effect = lambda c, o, key, until: Claim(key, 1)
    ports.reply.draft_answer.side_effect = lambda e, i, rows: RoleResult(i, (CardDraft("reply_draft", i.work_type, {"text": "[TEST]"}),))
    ports.schedule.consult_slots.return_value = [{"id": 1}]
    wishes = []
    ports.schedule.read_wish.side_effect = lambda *args: wishes.append(args[-2]) or args[-1]
    scope = Scope(uuid4(), uuid4(), uuid4(), today)
    event = Incident(scope.org_id, uuid4(), "request", uuid4(), 1, kind, scope, "[TEST]")
    with patch.object(documents, "other_child_names", lambda *_: ()):
        results = dispatch(event, ports, Claim(uuid4(), 1), body=body, parallel=False, supervisor=supervisor,
                           lease_until=datetime.max.replace(tzinfo=timezone.utc))
    found = []
    for r in results:
        if r.item.work_type == "consultation":
            state = ("held" if r.holds or r.reports else "asked" if r.needs_info else "offered" if r.cards else "dropped")
            found.append(dict(quote=body[slice(*r.item.evidence_span)] if r.item.evidence_span else str(body), state=state, wish=""))
    for row, wish in zip([row for row in found if row["state"] != "held"], wishes):
        row["wish"] = wish
    return found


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
