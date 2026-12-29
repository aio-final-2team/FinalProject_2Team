"""[TEST] 상담 신청 글 하나가 첫 후보 셋이 되기까지를 DB 없이 돈다. 분류·희망 읽기 AI와 앱 함수는 그대로 쓰고, DB는 빈 시간표로 바꾼다.

재려는 코드의 저장소 최상위에서 돌린다. 오늘은 2026-12-28(월) 10시로 고정한다.
OPENAI_API_KEY=... PYTHONPATH=.:apps/api python <이 파일> run after 3   # 글마다 3번, raw/after.json
python <이 파일> score before after   # 저장된 결과 채점(모델 호출 없음)
"""

import json
import os
import sys
import threading
from collections import Counter
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 28)


def patch():
    from app.core.schedule import KST
    from app.modules.orchestration import entry
    from app.modules.consultations import ports, slots
    from app.modules.requests import commands, supervisor, ports as rports
    from app.modules.documents import ports as dports
    from app.modules.memories import memories
    from agents.ask import About

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 28, 10, tzinfo=KST).astimezone(tz)

    class Rows(list):
        def all(self):
            return self

        def mappings(self):
            return self

    class Conn:
        """빈 시간표: 물은 구간에서 9시부터 17시까지 정각이 다 비었다."""

        def scalars(self, *a, **k):
            return Rows()

        def scalar(self, *a, **k):
            return None

        def execute(self, stmt, p=None, **k):
            if "generate_series" not in str(stmt):
                return Rows()
            t, found = p["start"], Rows()
            while t + timedelta(minutes=30) <= p["end"]:
                if t.astimezone(KST).minute == 0 and t > p["now"]:
                    found.append(dict(start=t, end=t + timedelta(minutes=30), room_id=1, room="상담실"))
                t += timedelta(minutes=30)
            return Rows(found[: p["limit"]])

    local, ids = threading.local(), {k: uuid4() for k in ("org", "room", "child", "parent", "teacher", "rid")}

    def req():
        return dict(
            id=ids["rid"],
            org_id=ids["org"],
            classroom_id=ids["room"],
            child_id=ids["child"],
            requester_id=ids["parent"],
            assignee_id=ids["teacher"],
            type="consultation",
            status="classified",
            body=local.body,
            consult_mode="in_person",
        )

    def said(*a, **k):
        return [dict(id=1, body=local.body, sender_role="parent")]

    for m in (entry, ports, slots):
        m.datetime = Clock
    for m in (entry, ports):
        m.transaction = lambda: nullcontext(Conn())
    for m in (commands, rports):
        m.get_request, m.messages = (lambda *a, **k: req()), said
    dports.closed_spans, dports.other_child_names = (lambda *a: []), (lambda *a: [])
    for m in (memories, ports):
        m.load_preferences = lambda *a: []
    slots.slot_rules = lambda *a: []
    supervisor.request_model = lambda event: supervisor.Door("분류", About())
    entry.audit.incident_run = lambda *a: nullcontext()
    return local, ids


def main(label, reps):
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY가 없어요")
    os.environ.setdefault("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    local, ids = patch()
    from agents.graphs.role_tools import SourceClassifier
    from agents.graphs.role_worker import consultation_items, run_worker
    from app.core.schedule import KST
    from app.modules.consultations import slots
    from app.modules.orchestration import entry
    from app.modules.orchestration.interfaces import Incident, Scope, WorkItem
    from app.modules.requests import requests, supervisor

    real_ask = slots.ask

    def ask(*a, **k):
        try:
            local.wish = real_ask(*a, **k)
        except Exception as e:
            local.wish = f"실패 {type(e).__name__}"
            raise
        return local.wish

    slots.ask = ask

    def one(job):
        case, rep = job
        local.body = body = case["body"]
        local.wish = "안 부름"
        scope = Scope(ids["org"], ids["room"], ids["parent"], TODAY, ids["teacher"], ids["child"], ids["parent"])
        event = Incident(ids["org"], ids["rid"], "request", ids["rid"], 1, "consultation", scope, "probe")
        r = object.__new__(entry._Run)
        r.event, r.body, r.inputs, r.plan = event, body, {}, {}
        planner = SourceClassifier(r, "consultation", TODAY)
        proposal = supervisor.classify_request("consultation", supervisor.safe_body(body), planner, TODAY, {})
        whole, pieces = requests.mixed_items("consultation", body, proposal)
        if pieces:
            pieces, prefs, wanted = r.group_consultations(pieces, proposal)
            items = {WorkItem(i, j, s): f for i, (j, s, f) in enumerate(pieces, 1)}
        else:  # 종류가 하나뿐인 글은 앱에서 dispatch()가 같은 분류 답으로 나누고 묶는다. 그 줄을 그대로 옮겼다
            again = SourceClassifier(SimpleNamespace(json=lambda *_: proposal), "consultation", TODAY)
            whole, pieces = supervisor.classify_items("consultation", body, again)
            items = {WorkItem(i, j, s): f for i, (j, s, f) in enumerate(pieces, 1)}
            items, prefs, wanted = consultation_items(
                items, supervisor.safe_body(body), TODAY, 0, again.items, merge=True
            )
        todo = [(item, f) for item, f in items.items() if item.work_type == "consultation"]
        offers = []
        for item, fields in todo:
            part = body[slice(*item.evidence_span)]
            owners = entry.owner_ports(consult_body=part if part != body else None)
            inputs = dict(slot_preferences=prefs, slot_wanted=wanted, claims={})
            (result,) = run_worker(owners, event, [(item, part, fields)], inputs, None)
            offers.append(
                dict(
                    body=part,
                    wanted=wanted.get(item),
                    ai=local.wish,
                    asks=list(result.needs_info),
                    hold=[h.code for h in result.holds],
                    slots=[
                        s["start"].astimezone(KST).strftime("%Y-%m-%d %H:%M")
                        for c in result.cards
                        for s in c.payload["slots"]
                    ],
                )
            )
        return dict(id=case["id"], rep=rep, classified=bool(proposal), offers=offers)

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, [(c, n) for n in range(1, reps + 1) for c in CASES]))
    (HERE / "raw").mkdir(exist_ok=True)
    (HERE / "raw" / f"{label}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    score([label])


def fits(slot, want):
    day, clock = slot.split()
    return (
        day in want.get("days", [day])
        and day not in want.get("not_days", ())
        and date.fromisoformat(day).weekday() in want.get("weekdays", range(7))
        and date.fromisoformat(day).weekday() not in want.get("not_weekdays", ())
        and want.get("start", ["00:00"])[0] <= clock <= want.get("start", [0, "24:00"])[1]
    )


def right(row, want):
    """상담 카드가 한 장이고, 후보 셋이 모두 정답 안이어야 맞음."""
    if len(row["offers"]) != 1:
        return False
    offer = row["offers"][0]
    if want.get("ask"):
        return bool(offer["asks"]) and not offer["slots"]
    got = offer["slots"]
    return (
        bool(got)
        and all(fits(s, want) for s in got)
        and fits(got[0], want.get("first", {}))
        and {s.split()[0] for s in got} != {want.get("not_only_day")}
    )


def score(labels):
    runs = {name: json.loads((HERE / "raw" / f"{name}.json").read_text(encoding="utf-8")) for name in labels}
    total, group, full = Counter(), Counter(), Counter()
    for case in CASES:
        line = []
        for name in labels:
            rows = [r for r in runs[name] if r["id"] == case["id"]]
            ok = sum(right(r, case["want"]) for r in rows)
            total[name] += ok
            group[name, case["group"]] += ok
            full[name] += len(rows)
            line.append(f"{name} {ok}/{len(rows)}")
        print(case["id"], " · ".join(line), "|", case["body"])
        for name in labels:
            for r in runs[name]:
                if r["id"] == case["id"] and not right(r, case["want"]):
                    print(
                        "     ✗",
                        name,
                        r["rep"],
                        [
                            (o["slots"] or o["asks"] or o["hold"], "AI:", o["ai"], "구절:", o["wanted"])
                            for o in r["offers"]
                        ],
                    )
    for g in dict.fromkeys(c["group"] for c in CASES):
        print(g, {name: group[name, g] for name in labels})
    for name in labels:
        ai = [o["ai"] for r in runs[name] for o in r["offers"]]
        print(
            "합계",
            name,
            f"{total[name]}/{full[name]}",
            "· 분류 실패",
            sum(not r["classified"] for r in runs[name]),
            "· 희망 AI 안 부름",
            ai.count("안 부름"),
            "· 희망 AI 실패",
            sum(isinstance(a, str) and a.startswith("실패") for a in ai),
        )


if __name__ == "__main__":
    score(sys.argv[2:]) if sys.argv[1] == "score" else main(sys.argv[2], int((sys.argv[3:] or ["3"])[0]))
