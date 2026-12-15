"""두 구조를 같은 사건으로 실행해요. 기본 시연은 측정 자료와 분리해요."""

import argparse
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Lock

from tools.eval_compare import env

OUTPUT = env.ROOT / "data/evaluation/agent_compare/2026-12-16"


def demos():
    from app.mock import seed

    child = {"child_id": str(seed.CHILD)}
    return [
        {"id": "science", "event": [
            {"id": "check", "at": "2026-12-07T14:00:00+09:00", "action": "notice_shift",
             "body": "별빛반 과학관 견학을 앞두고 일정표와 통신문의 날짜와 요일을 점검해 주세요.",
             "triggers": ["event_check"]},
            {"id": "confirm", "at": "2026-12-09T14:00:00+09:00", "action": "director_confirm",
             "body": "원장이 과학관 견학일을 12월 10일 목요일로 확인하고 통신문을 바로잡았어요."},
            {"id": "close", "at": "2026-12-09T15:30:00+09:00", "triggers": ["daily_note"],
             "body": "별빛반 오늘 알림장 마감 시각이에요.",
             "scope": {"activities": "블록을 함께 쌓고 산책길에서 나뭇잎 모양을 살펴봤어요."}},
        ]},
        {"id": "meal", "event": [
            {"id": "ask", "request_types": ["inquiry", "consultation"],
             "body": "하늘이 어제 알림장에 적힌 점심 메뉴가 궁금해요. 식사 습관 상담도 오늘 오후에 가능할까요?",
             "scope": {**child, "guardian_id": str(seed.PARENT)}},
            {"id": "select", "at": "2026-12-09T14:10:00+09:00", "action": "teacher_confirm",
             "body": "교사가 제안된 첫 빈 시간을 선택해요.", "scope": child},
            {"id": "summary", "at": "2026-12-09T17:00:00+09:00", "triggers": ["consult_summary"],
             "body": "하늘이 상담 대본이 도착했어요. 담임 확인용 비공개 기록을 남겨 주세요.",
             "scope": child, "transcript": "consult-01"},
        ]},
    ]


def run_case(design, case, *, model_factory=env.Metered):
    from agents.compare.runner import run_case as execute

    return execute(design, case, fixtures=env, model_factory=model_factory)


def _call(name, **args):
    return {"tool": name, "args": args}


def _action(data):
    jobs = data["jobs"]
    body = data["body"]
    tools = {t["name"] for t in data["tools"]}
    history = {h["tool"]: h["result"] for h in data["history"]}
    if any(isinstance(r, dict) and "error" in r for r in history.values()) and "hold" not in history:
        return _call("hold", reason="조회 또는 작성 실패")
    topic = next((t for t in ("과학관", "재롱잔치", "크리스마스") if t in body), "")
    if "event_check" in jobs or "correction" in jobs:
        if "event_check" not in history:
            return _call("event_check", query=topic)
        check = history["event_check"]
        facts = check.get("facts", [])
        ids = [f["id"] for f in facts]
        if check.get("conflicts"):
            reason = ", ".join(f"{f['id']} {f['date']}" for f in facts)
            if "event_check" in jobs and "hold" not in history:
                return _call("hold", reason=reason)
            if "open_cards" not in history:
                return _call("open_cards")
            if any(c["draft"].get("purpose") == "correction" for c in history["open_cards"]):
                return {"done": True}
            if "draft_answer" not in tools:
                if "report_to_supervisor" not in history:
                    return _call("report_to_supervisor", reason=reason, needed="correction")
            elif "write_card" not in history:
                day = next(f for f in facts if f["source"] == "schedule")
                return _call("write_card", kind="reply_draft", payload={
                    "purpose": "correction", "text": f"원장 확인 후 {topic} {day['date']}({day['weekday']})로 정정해요.",
                    "evidence_ids": ids})
        elif facts and "write_card" not in history:
            return _call("write_card", kind="director_report", payload={
                "text": f"{topic} {facts[0]['date']}({facts[0]['weekday']}) 일치", "evidence_ids": ids})
    if "photo" in jobs and "검토" in body:
        if "photo_results" not in history:
            return _call("photo_results")
        photos = history["photo_results"]
        if isinstance(photos, list):
            if any(p["consent_missing"] for p in photos):
                if "hold" not in history:
                    return _call("hold", reason="동의 확인 필요")
                if "report_to_supervisor" not in history:
                    return _call("report_to_supervisor", reason="동의 확인 필요", needed="human")
            if "write_card" not in history:
                labels = ["흐림" if p["status"] == "blurry" else "미동의" if p["consent_missing"]
                          else "자동 공개 후보" if p["publishable"] else "모호, 확인 필요" for p in photos]
                return _call("write_card", kind="needs_info", payload={
                    "text": ", ".join(labels), "evidence_ids": [p["id"] for p in photos]})
    if "consult_prep" in jobs:
        for name in ("consult_history", "child_records"):
            if name not in history:
                return _call(name)
        if "write_card" not in history:
            records, bookings = history["child_records"], history["consult_history"]
            return _call("write_card", kind="director_report", payload={
                "text": " ".join([r["content"] for r in records] + [r["start"] for r in bookings]),
                "evidence_ids": [r["record_id"] for r in records] + [r["id"] for r in bookings]})
    if "daily_note" in jobs and "draft_daily_notes" not in history:
        if not topic:
            return _call("draft_daily_notes")
        if "calendar" not in history:
            return _call("calendar", query=topic)
        lines = [line for row in history["calendar"] for line in row["content"].splitlines()
                 if ("물병" in line and "도시락" in line) or "의상" in line]
        return _call("draft_daily_notes", supplies=lines[0].removeprefix("- ") if lines else "")
    if ("inquiry" in jobs or "complaint" in jobs) and "draft_answer" not in history:
        if "어제 알림장" in body and "daily_notes" not in history:
            return _call("daily_notes", date="2026-12-08")
        if "관찰" in body and "child_records" not in history:
            return _call("child_records")
        if "documents" not in history and "child_records" not in history and "daily_notes" not in history:
            return _call("documents", doc_type="policy" if "귀가" in body else "notice", query=topic or body)
        return _call("draft_answer")
    if "consultation" in jobs:
        if "consult_slots" not in history:
            day = re.search(r"\d{4}-\d\d-\d\d", body)
            return _call("consult_slots", date=day[0] if day else env.START.date().isoformat())
        if not history["consult_slots"] and "write_card" not in history:
            return _call("write_card", kind="needs_info", payload={"text": "다른 희망일을 알려 주세요."})
        if history["consult_slots"] and "error" not in history["consult_slots"] and "write_card" not in history:
            return _call("write_card", kind="consult_slots", payload={})
    if "consult_summary" in jobs and "summarize_consultation" not in history:
        return _call("summarize_consultation")
    return {"done": True}


class Offline:
    """사건 입력과 도구 결과만 읽는 결정적 대역이에요. 정답표는 받지 않아요."""

    def __init__(self, role, calls):
        self.role = role

    def json(self, system, user):
        from agents import consultations
        from app.core.request_rules import classify

        data = json.loads(user)
        if "request_type" in data:
            return classify(data["request_type"], data["body"])
        if "instruction" in data:
            return {"jobs": [data["instruction"].get("needed", "inquiry")]}
        if "jobs" in data:
            return _action(data)
        if self.role == "GATHER":
            return {"calls": [], "done": True}
        if self.role == "CHECKER":
            return {"passed": True, "issues": []} if "chunks" in data else {"checks": []}
        if "transcript" in data:
            return consultations.summarize(data["transcript"], stub=True, day=env.START.date())
        if "chunks" in data:
            chunk = data["chunks"][0]
            quote = next((s for s in chunk["content"].splitlines() if "점심:" in s), chunk["content"])
            return {"text": quote, "evidence": [{**chunk, "quote": quote}]}
        return {"child": data["child_memo"], "requests": []}


class Budget:
    def __init__(self, limit):
        self.remaining = limit
        self.lock = Lock()

    def reserve(self):
        with self.lock:
            if self.remaining <= 0:
                raise RuntimeError("실호출 상한에 도달했어요")
            self.remaining -= 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", choices=("A", "B", "both"), default="both")
    parser.add_argument("--cases", type=Path, help="사건 배열 JSON 파일. 생략하면 시연 두 건을 실행해요.")
    parser.add_argument("--reps", type=int)
    parser.add_argument("--output", type=Path, help="새 JSONL 파일에 기록해요.")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--max-api-calls", type=int, default=3000)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.live and not os.getenv("OPENAI_API_KEY"):
        parser.error("[TEST] 실측 키가 필요해요")
    env.configure()
    from agents.compare.designs import DESIGNS

    cases = json.loads(args.cases.read_text()) if args.cases else demos()
    reps = args.reps if args.reps is not None else (2 if args.cases else 1)
    if reps < 1 or args.max_api_calls < 1 or not cases:
        parser.error("[TEST] 반복·상한·사건 수는 양수여야 해요")
    names = "AB" if args.design == "both" else args.design
    mode = "live" if args.live else "offline"
    folder = OUTPUT / ("raw" if args.cases else "smoke")
    path = args.output or folder / f"{mode}-{names}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    factory = partial(env.Metered, reserve=Budget(args.max_api_calls).reserve) if args.live else Offline
    env.up()

    failed = False
    lock = Lock()

    def pair(case):
        errors = False
        for name in order:
            print(f"[TEST] 시작 {rep} {name} {case['id']}", flush=True)
            row = run_case(DESIGNS[name], case, model_factory=factory)
            print(f"[TEST] 종료 {rep} {name} {case['id']} {row['seconds']}s {row['totals']}", flush=True)
            with lock:
                print(json.dumps(dict(row, rep=rep, design=name, mode=mode), ensure_ascii=False), file=out, flush=True)
            errors |= any("error" in step for step in row["steps"])
        return errors

    with path.open("x", encoding="utf-8") as out, ThreadPoolExecutor(args.jobs) as pool:
        for rep in range(1, reps + 1):
            order = names if rep % 2 else names[::-1]
            for errors in pool.map(pair, cases):
                failed |= errors
    print(f"[TEST] 저장 {os.path.relpath(path, env.ROOT)}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
