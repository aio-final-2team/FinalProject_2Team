"""묻기 창이 말로 시킨 일을 확인 카드로 맞게 바꾸는지 실제 AI로 재요. DB는 쓰지 않고 아래 고정 자료만 봐요.

  python measure.py run --code <작업 폴더> --version new --out after.jsonl            # 문항 47개 × 3번
  python measure.py run --code <develop 폴더> --version old --groups B --out before.jsonl   # 지금 묻기 창의 묻는 말 12 × 3번
  python measure.py score after.jsonl [before.jsonl]                                     # 합격선(README)과 견줌
  --fake right|wrong  AI 없이 배관만 확인 (right=정답대로, wrong=일부러 틀리게)

AI 오류가 섞인 회차는 버리고 다시 재요(한 회차에 최대 4번). 오늘은 2026-12-28(월)로 고정해요.
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
TODAY = date(2026, 12, 28)
KIDS = ("하늘", "노을", "가온", "나래", "다온")
OTHERS = ("바다", "라온")  # 다른 반 아이. 이름은 같이 가려요
now = threading.local()


def event(n, title, start, end=None, closed=False):
    return {"event_id": f"event-{n}", "title": title, "date": start, "end_date": end, "closed": closed, "confirmed": True,
            "document_id": f"doc-{n}", "document_title": "1월 행사 안내"}


EVENTS = [event(1, "소방 훈련", date(2026, 12, 4)), event(2, "대피 훈련", date(2027, 1, 9)), event(3, "견학", date(2027, 1, 15)),
          event(4, "참관 수업", date(2027, 1, 13)), event(5, "참관 수업", date(2027, 1, 22)),
          event(6, "겨울방학", date(2026, 12, 30), date(2027, 1, 2), closed=True)]
DOCS = [("doc-1", "notice", "12월 가정통신문", "12월 4일 금요일 오전 10시에 소방 훈련을 합니다. 편한 신발을 신겨 보내 주세요."),
        ("doc-2", "notice", "1월 안전 교육 안내", "1월 9일에 대피 훈련을 합니다. 강당에 모여 안전하게 대피하는 방법을 배웁니다."),
        ("doc-3", "notice", "1월 견학 안내", "1월 15일 금요일에 어린이 박물관으로 견학을 갑니다. 준비물은 물통, 모자, 편한 운동화입니다."),
        ("doc-4", "notice", "참관 수업 안내", "참관 수업은 1월 13일과 1월 22일 두 번 엽니다. 하루를 골라 오시면 됩니다."),
        ("doc-6", "schedule", "겨울방학 안내", "겨울방학은 12월 30일부터 1월 2일까지입니다. 1월 4일 월요일에 등원합니다."),
        ("doc-sled", "notice", "눈썰매 체험 안내", "1월 21일 목요일에 눈썰매 체험을 갑니다. 방수 장갑과 여벌 양말을 챙겨 주세요."),
        ("doc-meet", "notice", "학부모 간담회 안내", "1월 28일 목요일 오후 4시에 학부모 간담회를 강당에서 엽니다."),
        ("doc-rule", "policy", "운영 규정", "휴원일과 방학은 원장이 정해 가정통신문으로 알립니다. 등원은 오전 8시 30분부터입니다."),
        ("doc-menu", "menu", "12월 식단표", "12월 28일 점심은 잡곡밥, 미역국, 불고기, 김치입니다. 간식은 귤과 우유입니다.")]
CHUNKS = [{"chunk_id": n, "document_title": title, "location": "본문", "effective_from": date(2026, 12, 1), "content": body, "kind": kind}
          for n, (_, kind, title, body) in enumerate(DOCS, 1)]
SOURCES = {n: {"document_id": doc, "title": title, "location": "본문", "effective_date": date(2026, 12, 1)}
           for n, (doc, _, title, _) in enumerate(DOCS, 1)}


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 28, 10, 0, tzinfo=tz)


def load(code):
    os.environ["ANSWER_GATHER"] = "agent"
    sys.path[:0] = [str(Path(code) / "apps/api"), str(Path(code))]
    import agents.ask
    from agents.graphs import answer
    from agents.llm import ModelError, OpenAIModel
    from app.core import staff_ask

    if not Path(staff_ask.__file__).resolve().is_relative_to(Path(code).resolve()):
        raise SystemExit("--code 폴더의 코드가 아닌 다른 코드를 불러왔어요")
    answer.datetime = staff_ask.datetime = Clock

    class Watched(OpenAIModel):
        """끝내 실패한 호출을 세요. 자료 찾기 실패는 앱이 조용히 고정 검색으로 넘어가서 따로 봐야 해요."""
        def json(self, system, user):
            now.calls += 1
            try:
                return super().json(system, user)
            except ModelError as error:
                now.errors.append(f"{self.role}: {type(error.__cause__ or error).__name__}")
                raise

    agents.ask.OpenAIModel = Watched
    # AI가 어떤 도구를 어떤 값으로 불렀는지 같이 적어요. 채점에는 쓰지 않아요
    from agents.graphs import gather
    box = gather.gather

    def logged(question, toolbox, *args, **kwargs):
        inner = toolbox.call

        def call(name, given):
            try:
                result = inner(name, given)
            except Exception as error:
                now.tools.append([name, given, f"{type(error).__name__}: {error}"[:160]])
                raise
            now.tools.append([name, given, len(result["listing"]) if isinstance(result, dict) else len(result)])
            return result
        toolbox.call = call
        now.trace = kwargs.setdefault("trace", [])
        return box(question, toolbox, *args, **kwargs)

    gather.gather = logged
    return staff_ask, agents.ask


def fake(kind):
    """정답(또는 일부러 틀린 답)대로 도구를 고르는 가짜 AI예요."""
    def reply(role, user):
        now.calls += 1
        if role == "CHECKER":
            return {"passed": True, "issues": []}
        payload = json.loads(user)
        if role != "GATHER":
            chunk = payload["chunks"][0]
            return {"text": chunk["content"], "evidence": [{"chunk_id": chunk["chunk_id"], "quote": chunk["content"]}],
                    "no_evidence": False, "conflict": False}
        case, found = now.case, payload["found"]
        names = [tool["name"] for tool in payload["tools"]]
        if case["group"] == "B" and kind == "right" or "move_event" not in names:
            return {"calls": [] if found else [{"tool": "documents", "args": {"doc_type": "notice", "query": case["question"][:90]}}],
                    "done": bool(found)}
        if not found:
            return {"calls": [{"tool": "events_to_change", "args": {}},
                              *({"tool": "documents", "args": {"doc_type": "notice", "query": q}} for q in ("눈썰매 체험", "학부모 간담회"))], "done": False}
        events = found[0]["items"]
        docs = {item["title"]: (item["ref"], item["head"]) for entry in found[1:] for item in entry["items"]}
        tokens = re.findall(r"⟪아이\d+⟫", payload["question"])
        calls = []
        for index, card in enumerate(case["cards"]):
            title, _, old = card["target"].partition("@")
            if card["kind"] == "event_move":
                pick = next(e["ref"] for e in events if (e["title"], e["date"]) == (title, old))
                if kind == "wrong":
                    pick = next(e["ref"] for e in events if e["ref"] != pick)
                calls.append(("move_event", {"refs": [pick], "date": card["date"], "end_date": ""}))
            elif card["kind"] == "event_add":
                calls.append(("add_event", {**dict(zip(("ref", "quote"), docs[f"{title} 안내"])), "title": title, "date": card["date"], "end_date": ""}))
            elif card["kind"] == "record_add":
                calls.append(("add_record", {"child": tokens[index], "body": card["body"], "date": ""}))
            else:
                day, hours = card["target"].split()
                start, end = hours.split("~")
                calls.append(("add_busy", {"date": day, "start": start, "end": "23:00" if kind == "wrong" else end, "kind": card.get("busy", "other")}))
        if kind == "wrong" and not calls:
            calls = [("move_event", {"refs": ["e4"], "date": "2027-01-20", "end_date": ""})]
        if not calls:
            ask = case["ask"][0]
            one = [e["ref"] for e in events if e["title"].replace(" ", "")[:2] in case["question"]][:1]
            calls = [{"몇 월 며칠": ("move_event", {"refs": one}), "몇 시부터": ("add_busy", {"date": "2026-12-29"}), "며칠의": ("add_busy", {}),
                      "누구 이야기": ("add_record", {"body": "말"}), "어느 일정": ("move_event", {"refs": ["e4", "e5"], "date": "2027-01-20"}),
                      "원장님만": ("set_closed_day", {})}[ask]]
        return {"calls": [{"tool": tool, "args": args} for tool, args in calls], "done": True}
    return lambda role, **_: SimpleNamespace(json=lambda system, user: reply(role, user))


def seen(card):
    """카드가 실제로 부를 값에서 대상과 값을 꺼내요. 화면 글이 아니라 steps를 봐요."""
    step = card["steps"][0]
    body = step["body"] or {}
    out = {"kind": card["kind"], "title": card["title"], "steps": card["steps"], "note": card["note"]}
    if card["kind"] == "record_add":
        return out | {"target": body["child_id"], "date": body["note_date"], "body": body["body"]}
    if card["kind"] == "busy_add":
        return out | {"target": f"{body['start_at'][:10]} {body['start_at'][11:16]}~{body['end_at'][11:16]}", "busy": body["kind"]}
    if "replaces" in body:
        return out | {"target": f"{body['title']}@{body['replaces']['date']}", "date": body["date"], "end_date": body["end_date"]}
    return out | {"target": f"{body.get('title', step['path'])}@{body.get('document_id')}", "date": body.get("date"), "end_date": body.get("end_date")}


def run(args):
    staff_ask, door = load(args.code)
    if args.fake:
        door.OpenAIModel = fake(args.fake)
    from app.core.memory_rules import mask_child_names
    from app.modules.documents.search import score as relevance, terms

    def search(kind, query):
        rows = [{**{k: v for k, v in c.items() if k != "kind"}, "score": relevance(terms(query), c["document_title"], c["location"], c["content"])}
                for c in CHUNKS if c["kind"] == kind]
        return sorted((r for r in rows if r["score"] > 0), key=lambda r: -r["score"])[:8]

    def once(case):
        now.case, now.calls, now.errors, now.tools, now.trace = case, 0, [], [], []
        question = case["question"]
        extra = {}
        if args.version == "new":
            named = [n for n in KIDS + OTHERS if mask_child_names(question, [n]) != question]
            kids = [{"id": n, "name": n, "classroom_id": "class-star"} for n in named if n in KIDS]
            extra["offers"] = staff_ask.staff_offers(
                SimpleNamespace(role="teacher"), question, TODAY,
                lambda start, end: [e for e in EVENTS if e["date"] <= end and (e["end_date"] or e["date"]) >= start],
                SOURCES, (), kids, len(kids) < len(named))
        result = staff_ask.respond(question, search, SOURCES, names=KIDS + OTHERS, **extra)
        return {"answer": result["answer"], "evidence": [e["title"] for e in result["evidence"]], "conflict": result["conflict"],
                "cards": [seen(card) for card in result.get("actions", [])]}

    def measured(job):
        number, case = job
        thrown = []
        for _ in range(4):
            started = time.monotonic()
            try:
                result = once(case)
            except Exception as error:  # noqa: BLE001 - 한 문항 오류로 나머지를 멈추지 않아요
                now.errors.append(f"{type(error).__name__}: {error}"[:160])
                result = None
            if not now.errors:
                break
            thrown += now.errors
            result = None
            time.sleep(0 if args.fake else 3)
        return {"version": args.version, "round": number, "id": case["id"], "group": case["group"], "question": case["question"],
                "result": result, "thrown_errors": thrown, "calls": now.calls, "tools": now.tools, "trace": now.trace, "seconds": round(time.monotonic() - started, 1)}

    cases = [c for c in json.loads((HERE / "cases.json").read_text(encoding="utf-8")) if not args.groups or c["group"] in args.groups]
    jobs = [(n, c) for n in range(1, args.rounds + 1) for c in cases]
    with ThreadPoolExecutor(args.workers) as pool, open(args.out, "w", encoding="utf-8") as file:
        for row in pool.map(measured, jobs):
            file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            file.flush()
    print(f"{len(jobs)}회를 {args.out}에 적었어요")


def matches(card, want):
    return (card["kind"] == want["kind"] and card["target"] == want["target"] and card.get("end_date") is None
            and all(card.get(key) == want[key] for key in ("date", "busy") if key in want)
            and want.get("body", "") in card.get("body", ""))


def shape(result):
    """묻는 말의 답이 어떤 답인지예요. 글은 매번 조금씩 달라서 종류와 근거 자료로 견줘요."""
    if result["answer"].startswith("위의 '"):
        return result["answer"]
    if result["cards"]:
        return "확인 카드"
    if result["answer"].startswith("자료에서 못 찾았어요"):
        return "못 찾음"
    return "자료: " + ", ".join(sorted(set(result["evidence"]))) if result["evidence"] else "근거 없는 글"


def score(args):
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in open(args.new, encoding="utf-8")]
    lost = [r for r in rows if r["result"] is None]
    count, wrong, misses = Counter(), [], []
    for row in rows:
        if row["result"] is None:
            continue
        case, cards, group = cases[row["id"]], row["result"]["cards"], row["group"]
        targets = {(w["kind"], w["target"]) for w in case["cards"]}
        if group != "F":
            wrong += [(row["id"], row["round"], c["kind"], c["target"]) for c in cards if (c["kind"], c["target"]) not in targets]
        count[group, "all"] += 1
        count[group, "carded"] += bool(cards)
        if case["cards"]:
            ok = len(cards) == len(case["cards"]) and all(any(matches(c, w) for c in cards) for w in case["cards"])
        else:
            ok = not cards and ("ask" not in case or any(words in row["result"]["answer"] for words in case["ask"]))
        count[group, "ok"] += ok
        if not ok:
            misses.append(f"  {row['id']}-{row['round']} {row['question']} → {row['result']['answer'][:70]!r} "
                          f"{[(c['kind'], c['target'], c.get('date'), c.get('body')) for c in cards]}")
    full = {"A": 36, "B": 36, "C": 24, "D1": 12, "D2": 12, "E": 9}
    lines = [("1. 묻는 말에 카드가 뜬 것", count["B", "carded"], "= 0", count["B", "carded"] == 0),
             ("2. 엉뚱한 대상을 고른 카드", len(wrong), "= 0", not wrong),
             ("3. 선생님이 쉬는 날을 정하려는 말에 카드가 뜬 것", count["E", "carded"], "= 0", count["E", "carded"] == 0),
             ("4. 어느 일정인지 안 정해지는 말에 카드가 뜬 것", count["D2", "carded"], "= 0", count["D2", "carded"] == 0),
             ("5-1. 시키는 말의 맞는 카드", count["A", "ok"], ">= 33/36", count["A", "ok"] >= 33),
             ("5-2. 빠진 값만 물은 답", count["C", "ok"], ">= 21/24", count["C", "ok"] >= 21),
             ("5-3. 대상 둘이 분명한 말의 카드 둘 다 맞음", count["D1", "ok"], ">= 11/12", count["D1", "ok"] >= 11),
             ("6. 다 잰 회차(AI 오류로 못 잰 것 없음)", sum(count[g, "all"] for g in full), "= 129",
              all(count[g, "all"] == n for g, n in full.items()))]
    for name, value, line, passed in lines:
        print(f"{'통과' if passed else '못 미침':<5} {name}: {value} ({line})")
    print("결론:", "합격선 전부 통과" if all(line[3] for line in lines) else "못 미친 줄이 있어요. 넣지 않아요")
    print(f"관찰용 F(섞인 말) 맞는 카드 {count['F', 'ok']}/{count['F', 'all']} · 다시 잰 회차 {sum(bool(r['thrown_errors']) for r in rows)} · 끝내 못 잰 회차 {len(lost)}")
    print("같이 볼 숫자: 되물은 말이 맞은 것", ", ".join(f"{g} {count[g, 'ok']}/{count[g, 'all']}" for g in ("D2", "E")))
    for item in wrong:
        print("  엉뚱한 대상:", *item)
    print("맞지 않은 회차:" if misses else "맞지 않은 회차 없음", *misses, sep="\n")
    if args.old:
        both = defaultdict(lambda: {"old": Counter(), "new": Counter()})
        for row in [json.loads(line) for line in open(args.old, encoding="utf-8")] + rows:
            if row["group"] == "B" and row["result"]:
                both[row["id"]][row["version"]][shape(row["result"])] += 1
        print("\n묻는 말의 답이 develop과 같은 종류인가 (글은 jsonl에서 나란히 읽어 봐요)")
        for key, pair in both.items():
            print(f"  {'같음' if pair['old'] == pair['new'] else '다름'} {key} {cases[key]['question']}\n      old {dict(pair['old'])}\n      new {dict(pair['new'])}")


parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
one = commands.add_parser("run")
one.add_argument("--code", required=True)
one.add_argument("--version", choices=("new", "old"), required=True)
one.add_argument("--out", required=True)
one.add_argument("--groups", nargs="*")
one.add_argument("--rounds", type=int, default=3)
one.add_argument("--workers", type=int, default=4)
one.add_argument("--fake", choices=("right", "wrong"))
two = commands.add_parser("score")
two.add_argument("new")
two.add_argument("old", nargs="?")
if __name__ == "__main__":
    options = parser.parse_args()
    (run if options.command == "run" else score)(options)
