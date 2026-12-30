"""[TEST] 실제 접수 분류→항목 검증→긴급 보고→담임 검토 계획을 DB 없이 잰다."""
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from threading import local
from types import SimpleNamespace

HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text())
TODAY = date(2026, 12, 30)
CURRENT = local()


def pipeline(case, model):
    from agents.graphs.role_tools import SourceClassifier
    from app.modules.orchestration import entry
    from app.modules.requests import audit, supervisor
    from app.modules.requests.requests import mixed_items

    body = supervisor.Dialogue([dict(id=1, sender_role="parent", body=case["body"])], None, reread=True)
    run = SimpleNamespace(body=body, plan={}, event=SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=TODAY)))
    planner = SourceClassifier(model, "inquiry", TODAY)
    proposal = supervisor.classify_request("inquiry", supervisor.safe_body(body), planner, TODAY, {})
    proposal = dict(proposal, items=supervisor.message_items(body, proposal.get("items")))
    whole, pieces = mixed_items("inquiry", body, proposal)
    mixed = [[job, list(span), fields] for job, span, fields in pieces]
    if pieces:
        pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    if whole["urgency"] == "urgent":
        proposal = dict(proposal, urgency="urgent")
    if not pieces and isinstance(proposal.get("items"), list) and any(
            isinstance(p, dict) and p.get("work_type") != "inquiry" for p in proposal["items"]):
        proposal = dict(proposal, items=[])
    if pieces:
        pieces, _, _ = entry._Run.group_consultations(run, pieces, proposal, whole)
    if not pieces:
        whole, pieces = supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: proposal))
    plan = audit.plan("inquiry", whole, pieces, proposal, body)
    final = [dict(work=job, quote=body[a:b], span=[a, b], fields=plan[i])
             for i, (job, (a, b), _) in enumerate(pieces, 1)]
    consultations = [p for p in final if p["work"] == "consultation"]
    retained = any(case.get("ask", "") in p["quote"] for p in consultations) if case["want"] else bool(consultations)
    # DB 저장 직전의 검증된 계획이다. 긴급과 함께 온 다른 업무는 by_hand=urgent로 담임에게 간다.
    return dict(proposal=proposal, handoff=planner.handoff, mixed=mixed, final=final,
                whole=whole, retained=retained, ok=retained == case["want"],
                urgent_ok=not case["urgent"] or whole["urgency"] == "urgent")


def run(out):
    from agents.ask import Door, MASKED
    from app.core import ai_runs
    from app.modules.orchestration import entry
    from app.modules.requests import supervisor

    ai_runs.record = lambda **_: None
    entry.audit.incident_run = lambda *_, **__: nullcontext()

    class Recorder:
        def json(self, system, user):
            door = Door("분류", MASKED)
            result = door.json(system, user)
            CURRENT.calls.append(dict(model=door.name, system_sha256=hashlib.sha256(system.encode()).hexdigest(), response=result))
            if CURRENT.save_prompt:
                out.with_suffix(".prompt.txt").write_text(system)
            return result

    supervisor.request_model = lambda _: Recorder()

    def one(job):
        case, rep = job
        CURRENT.calls, CURRENT.save_prompt = [], case["id"] == "original" and rep == 1
        me = SimpleNamespace(body=supervisor.Dialogue([dict(id=1, sender_role="parent", body=case["body"])], None, reread=True),
                             plan={}, event=SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=TODAY)))
        model = SimpleNamespace(json=lambda system, user: entry._Run.json(me, system, user))
        try:
            result = pipeline(case, model)
        except Exception as exc:
            result = dict(ok=False, urgent_ok=False, error=f"{type(exc).__name__}: {exc}")
        return dict(id=case["id"], rep=rep, want=case["want"], calls=CURRENT.calls, **result)

    out.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool, out.open("w") as stream:
        for row in pool.map(one, [(c, n) for c in CASES for n in range(1, c["reps"] + 1)]):
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            print(f"[TEST] {row['id']} {row['rep']} ok={row['ok']} urgent_ok={row['urgent_ok']}", flush=True)
    score(out)


def score(out):
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert Counter((r["id"], r["rep"]) for r in rows) == Counter(
        (c["id"], n) for c in CASES for n in range(1, c["reps"] + 1)), "[TEST] 회차가 빠졌거나 중복됐어요"
    summary = dict(total=len(rows), lost=sum(r["want"] and not r["ok"] for r in rows),
                   made=sum(not r["want"] and not r["ok"] for r in rows), errors=sum("error" in r for r in rows),
                   urgent_lost=sum(not r["urgent_ok"] for r in rows))
    summary["pass"] = not any(summary[k] for k in ("lost", "made", "errors", "urgent_lost"))
    print("[TEST] " + json.dumps(summary, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    mode, path = sys.argv[1:]
    if mode == "preflight":
        assert sum(c["reps"] for c in CASES) == 40
        Path(path).write_text(json.dumps(dict(tag="[TEST]", cases=len(CASES), total=40)) + "\n")
        print("[TEST] preflight 11 cases / 40 trials")
    elif mode == "score":
        score(Path(path))
    else:
        run(Path(path))
