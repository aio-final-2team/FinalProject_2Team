"""직접 쓴 글이 업무 카드로 갈지 문서 답으로 갈지, 문서 답이 나빠지지 않았는지 재요. 이 컴퓨터의 시험 DB와 가상 원만 써요.

python 재기.py run --name 후 --out 후.jsonl [--kinds 카드 문서]   (작업 폴더 맨 위에서. 고치기 전 판은 그 판의 폴더에서)
python 재기.py judge 전.jsonl 후.jsonl --out 답.jsonl
python 재기.py score 답.jsonl
"""

import argparse
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(Path.cwd() / "apps/api"), str(Path.cwd())]
LABELS = {"오늘 일정": "today", "남은 업무": "left", "알림장 준비": "notes", "상담 준비": "consult"}
CARD = re.compile(r"^위의 (.+) 버튼에서 바로 볼 수 있어요\.$")
JUDGE = """유치원 선생님이 AI에게 물은 글과 AI의 답을 판정한다. 오늘은 2026-12-23(수)이고, 묻는 사람은 만 4세 별빛반 담임이다.
"줄 사실"은 원 자료에서 사람이 확인한 정답이다. 줄 사실에 없는 덧붙은 내용만으로 틀렸다고 하지 않는다.
correct: 답이 글이 묻는 핵심을 줄 사실과 맞게 알려 주면 true. 줄 사실과 다른 말을 하거나, 핵심을 알려 주지 않거나, 줄 사실에 답이 있는데 자료에서 못 찾았다고 하면 false.
"(검사 AI가 확인을 마치지 못한 답이에요. …)"라는 안내가 붙은 것은 보지 않고 내용만 본다.
JSON 하나: {"correct": bool, "why": "한 문장"}"""


def opened(answer):
    found = CARD.match(answer)
    return [LABELS.get(label, label) for label in re.findall(r"'([^']+)'", found[1])] if found else []


def run(args):
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    if make_url(os.environ["DATABASE_URL"]).host not in ("127.0.0.1", "localhost") or os.getenv("ANSWER_GATHER") != "agent":
        raise SystemExit("이 컴퓨터의 시험 DB와 ANSWER_GATHER=agent로만 돌려요")
    from app.core import users
    from app.core.db import transaction
    from app.modules.documents import staff_ask
    with transaction() as conn:
        teacher = users.get_user(conn.execute(text("SELECT id FROM users WHERE login_id='teacher01'")).scalar_one(), conn)
    cases = [case for case in json.loads((HERE / args.questions).read_text(encoding="utf-8")) if case["갈래"] in args.kinds]

    def one(job):
        number, case = job
        start = time.monotonic()
        try:
            result = staff_ask.ask(teacher, case["글"])
        except Exception as error:  # 한 문항 오류로 나머지를 멈추지 않아요
            result = {"answer": "", "evidence": [], "conflict": False, "오류": f"{type(error).__name__}: {error}"[:200]}
        return {"판": args.name, "바퀴": number, **case, "답": result["answer"], "근거": [e["title"] for e in result["evidence"]],
                "자료가 다름": result["conflict"], "연 카드": opened(result["answer"]), "초": round(time.monotonic() - start, 1),
                **({"오류": result["오류"]} if "오류" in result else {})}

    with ThreadPoolExecutor(args.workers) as pool, args.out.open("w", encoding="utf-8") as file:
        for row in pool.map(one, [(n, case) for n in range(1, args.rounds + 1) for case in cases]):
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()


def judge(args):
    """어느 판의 답인지 가리고 순서를 섞어 세 번씩 물어 많은 쪽으로 정해요."""
    from agents.llm import OpenAIModel
    rows = [json.loads(line) for path in args.files for line in path.read_text(encoding="utf-8").splitlines()]
    jobs = [i for i, row in enumerate(rows) if row["갈래"] == "문서" for _ in range(3)]
    random.Random(23).shuffle(jobs)

    def one(i):
        payload = {"글": rows[i]["글"], "줄 사실": rows[i]["정답 사실"], "답": rows[i]["답"] or "(답 없음)"}
        return i, OpenAIModel("CHECKER").json(JUDGE, json.dumps(payload, ensure_ascii=False))

    votes = defaultdict(list)
    with ThreadPoolExecutor(args.workers) as pool:
        for i, vote in pool.map(one, jobs):
            votes[i].append(vote)
    for i, got in votes.items():
        rows[i]["맞음"] = sum(bool(v["correct"]) for v in got) >= 2
        rows[i]["표"] = [bool(v["correct"]) for v in got]
        rows[i]["까닭"] = next(v.get("why", "") for v in got if bool(v["correct"]) == rows[i]["맞음"])
    args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    score(argparse.Namespace(file=args.out))


def score(args):
    rows = [json.loads(line) for line in args.file.read_text(encoding="utf-8").splitlines()]
    count = defaultdict(Counter)
    for row in rows:
        key = (row["판"], row["갈래"], row["바퀴"])
        count[key]["모두"] += 1
        count[key]["오류"] += "오류" in row
        count[key]["카드로 감"] += bool(row["연 카드"])
        if row["갈래"] == "카드":
            count[key]["그 카드만 엶"] += row["연 카드"] == [row["카드"]]
        else:
            count[key]["맞게 답함"] += row.get("맞음", False)
    for key in sorted(count):
        print(*key, dict(count[key]))
    for name, kind in sorted({key[:2] for key in count}):
        print(name, kind, "합", dict(sum((count[key] for key in count if key[:2] == (name, kind)), Counter())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run")
    one.add_argument("--name", required=True)
    one.add_argument("--questions", default="문항.json")
    one.add_argument("--rounds", type=int, default=3)
    one.add_argument("--kinds", nargs="+", default=["카드", "문서"])
    two = commands.add_parser("judge")
    two.add_argument("files", type=Path, nargs="+")
    for command in (one, two):
        command.add_argument("--out", type=Path, required=True)
        command.add_argument("--workers", type=int, default=4)
    commands.add_parser("score").add_argument("file", type=Path)
    args = parser.parse_args()
    {"run": run, "judge": judge, "score": score}[args.command](args)


if __name__ == "__main__":
    main()
