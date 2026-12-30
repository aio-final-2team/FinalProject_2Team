"""[TEST] 이어 쓴 말과 칸이 어긋나는지, 한 글을 나눌 때 등원과 "그날"을 잃지 않는지, 날을 모르는 질문에 되묻는지 실제 AI로 재요.

지어낸 글만 쓰고 DB는 쓰지 않아요. 저장소 최상위에서:
  OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 3 [differs|split|answer|B34 ...] > raw/after.jsonl
채점: python measure.py score raw/before.jsonl raw/after.jsonl   (옛 판에는 differs가 없어 split·answer만 재요)
AI가 답하지 못한 것은 틀린 것과 따로 세요.
"""
import importlib.util
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
AT_ONCE = 3  # 같은 AI를 쓰는 다른 시험을 막지 않게 세 개씩만 불러요


def read_differs(case, today):
    from agents.ask import About, Door
    from app.modules.requests import last_word
    value = last_word.differs(case["type"], case["q"], case["now"], case["then"], Door("투약·귀가 읽기", About(()), retry=True),
                              sent=today, day=date.fromisoformat(case["day"]))
    return dict(value=value)


def split(case, today):
    """앱이 하는 대로 나눠요. (종류, 새 요청이 될 글)"""
    from agents.graphs.role_tools import SourceClassifier
    from agents.situation import pick
    from app.modules.orchestration.entry import _Run
    from app.modules.requests import supervisor
    from app.modules.requests.requests import mixed_items

    kind, body, run = case["kind"], supervisor.Dialogue([dict(id=1, body=case["q"], sender_role="parent")]), object.__new__(_Run)
    run.event, run.body, run.plan = SimpleNamespace(request_type=kind, scope=SimpleNamespace(today=today)), body, {}
    planner = SourceClassifier(run, kind, today) if kind in ("medication", *supervisor.RISK_TYPES) else run
    who = dict(role="학부모(이 요청을 낸 보호자)", today=today, child="채온", classroom="별빛반", age_group=4)
    who = pick("classify_care", who) if kind in ("medication", "pickup") else who
    proposal = supervisor.classify_request(kind, supervisor.safe_body(body), planner, today, who)
    whole, pieces = mixed_items(kind, body, proposal)
    pieces = pieces or supervisor.classify_items(kind, body, SimpleNamespace(json=lambda *_: proposal))[1]
    quoted, made = [p for p in proposal.get("items") or () if isinstance(p, dict)], []
    for job, (a, b), fields in pieces:
        rows = supervisor.leans(body, (a, b), quoted) if hasattr(supervisor, "leans") else []
        made.append(dict(kind=job, text=supervisor.with_leans(body, a, b, rows) if rows else body[a:b], intent=fields.get("intent")))
    return dict(pieces=made, proposal=proposal)


def answer(case, today, chunks):
    from agents.ask import About, Door
    from agents.graphs import answer as writing
    found = [dict(chunk_id=i, document_id=f"d{i}", title=c["title"], location="본문", content=c["text"], score=1.0 - i * .1,
                  effective_from="2026-11-26", doc_type="notice") for i, c in enumerate(chunks, 1)]
    draft = writing.write_answer(case["q"], found, Door("답 쓰기", About(())), Door("답 검사", About(())), today=today,
                                 who=dict(role="학부모(이 요청을 낸 보호자)", today=today), reply_card=True)
    # 자료에 답이 없을 때 AI가 쓴 글(되묻는 글)은 검사를 넘으면 honest_text로 카드에 실려요
    return dict(text=draft.get("honest_text") or draft.get("text") or "", no_evidence=bool(draft.get("no_evidence")), issues=(draft.get("check_result") or {}).get("issues"),
                note=draft.get("teacher_note"))


def run(job):
    part, case, turn, spec = job
    start, today, result = time.monotonic(), date.fromisoformat(spec["today"]), {}
    try:
        result = (read_differs(case, today) if part == "differs" else split(case, today) if part == "split"
                  else answer(case, today, spec["answer"]["chunks"]))
    except Exception as error:  # noqa: BLE001 - 답을 못 받은 것으로 따로 세요
        result = dict(error=f"{type(error).__name__}: {str(error)[:160]}")
    return dict(part=part, id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), **result)


def judge_split(case, row):
    """(맞음, 큰 손해 목록). want 한 줄은 [글에 든 말, 갈 수 있는 종류, 붙어야 할 말, 붙으면 안 되는 말]이에요."""
    ok, harm = True, []
    if not row["pieces"]:
        return False, ["나누지 못함"]
    for word, kinds, carried, *never in case["want"]:
        piece = next((p for p in row["pieces"] if word in p["text"]), None)
        if piece is None or piece["kind"] not in kinds:
            ok = False
            got = piece and piece["kind"]
            if got == "pickup":
                harm.append("하원이 아닌 글이 하원으로")
            elif kinds == ["pickup"] or kinds == ["medication"]:
                harm.append("하원·투약 부탁이 다른 곳으로")
        elif carried and carried not in piece["text"]:
            ok = False
        elif never and never[0] in piece["text"].replace(case["q"], ""):
            ok = False
            harm.append("상관없는 날을 붙임")
        elif case["group"] == "등원" and kinds == ["inquiry"] and piece["intent"] == "notice" and case["kind"] == "medication":
            ok = False
            harm.append("등원 글이 알림이라 안 나뉨")
    return ok, harm


def judge(part, case, row):
    if part == "differs":
        if case["gold"] is None:
            return row["value"] is not None, []
        return row["value"] is case["gold"], ["어긋난 말을 뒤로 미룸"] if case["gold"] and row["value"] is False else []
    if part == "split":
        return judge_split(case, row)
    if case["ask_back"] is None:  # 이미 지난 견학을 물어 바로 답하는 것과 되묻는 것이 모두 맞아요
        return True, []
    said = [w for w in case["no"] if w in row["text"]]
    if case["ask_back"]:
        asks = any(w in row["text"] for w in ("어느 날", "며칠", "어떤 날", "언제", "날짜")) and row["no_evidence"]
        return asks and not said, ["모르는 날의 답을 씀"] if said or not row["no_evidence"] else []
    return not row["no_evidence"] and all(w in row["text"] for w in case["has"]) and not said, ["다른 날의 답을 씀"] if said else []


def score(*paths):
    spec = json.loads((HERE / "cases.json").read_text())
    cases = {c["id"]: c for c in [*spec["differs"], *spec["split"], *spec["answer"]["cases"]]}
    per = []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        lost, good, harms, wrong, right = [r for r in rows if "error" in r], Counter(), Counter(), Counter(), defaultdict(list)
        for r in (r for r in rows if "error" not in r):
            ok, harm = judge(r["part"], cases[r["id"]], r)
            good[r["part"], cases[r["id"]]["group"], ok] += 1
            right[r["id"]].append(ok)
            if cases[r["id"]].get("new"):
                good[r["part"], "이 가운데 두 번째 재기에 보탠 문항", ok] += 1
            if cases[r["id"]].get("third"):
                good[r["part"], "이 가운데 세 번째 재기에 보탠 문항", ok] += 1
            for one in harm:
                harms[one, r["id"]] += 1
            if not ok:
                shown = r.get("value") if r["part"] == "differs" else r.get("text") if r["part"] == "answer" else [(p["kind"], p["text"]) for p in r["pieces"]]
                wrong[r["id"], cases[r["id"]]["q"][:60], json.dumps(shown, ensure_ascii=False)[:300]] += 1
        per.append(right)
        print(f"== {path} · AI가 답하지 못함 {len(lost)}", *sorted({r['error'] for r in lost})[:3])
        for part, group in dict.fromkeys((p, g) for p, g, _ in good):
            print(f"{part} · {group}: {good[part, group, True]}/{good[part, group, True] + good[part, group, False]}")
        print("큰 손해:", sum(harms.values()), dict(harms))
        for part in ("differs", "split", "answer"):
            if seconds := sorted(r["seconds"] for r in rows if r["part"] == part):
                print(part, "가운데", seconds[len(seconds) // 2], "초")
        for key, n in sorted(wrong.items()):
            print("  틀림", n, *key, sep=" | ")
    if len(per) == 2:
        old, new = per
        worse = [i for i in old if i in new and all(old[i]) and sum(new[i]) * 2 < len(new[i])]
        print("원래 다 맞다가 절반 넘게 틀린 문항:", len(worse), worse)


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    from app.core import ai_runs
    from app.modules.requests import audit, supervisor
    from contextlib import nullcontext

    ai_runs.record = lambda **_: None
    audit.incident_run = lambda *_, **__: nullcontext()
    supervisor.request_model = lambda _: supervisor.SupervisorModel(None, [], target=dict(child_id="child-1", child_name="채온"), classroom="별빛반")
    assert os.getenv("LLM_MODEL_SUPERVISOR"), "실제 AI 이름이 없으면 규칙만 재게 돼요"
    spec, only = json.loads((HERE / "cases.json").read_text()), sys.argv[2:]
    new = importlib.util.find_spec("app.modules.requests.last_word") is not None
    parts = dict(differs=spec["differs"] if new else [], split=spec["split"], answer=spec["answer"]["cases"])
    jobs = [(part, c, t, spec) for part, group in parts.items() for c in group if not only or part in only or c["id"] in only for t in range(1, int(sys.argv[1]) + 1)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(run, jobs):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
