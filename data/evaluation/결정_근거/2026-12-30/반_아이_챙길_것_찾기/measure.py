"""[TEST] 담임의 'AI에게 묻기'를 앱 입구(POST /api/v1/staff/ask)로 불러 두 판을 같은 물음으로 재요.

python measure.py --repo <저장소> --prepare                    시험 DB를 비우고 가상 자료를 넣어요
python measure.py --repo <저장소> --out <결과.jsonl> [--times 3] [--ids c01,k02] [--skip 처음] [--jobs 6]
python measure.py --score <결과.jsonl> [--before <고치기 전 결과.jsonl>]

DATABASE_URL은 이 시험만 쓰는 빈 PG여야 해요(표를 비우고 시드를 다시 넣어요). AI는 실제로 부르고 원답을 calls에 남겨요.
"""

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "cases.json").read_text())
NOTES = json.loads((HERE / "care_notes.json").read_text())


def load(repo):
    os.chdir(repo)
    sys.path[:0] = [str(repo / "apps/api"), str(repo)]
    os.environ.update(DATA_BACKEND="db", ANSWER_GATHER="agent", EMBEDDING_MODEL="", LANGSMITH_TRACING="false",
                      JWT_SECRET="test" * 10, APP_ENV="test", DB_POOL_SIZE="10")


def prepare(repo):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from app.core.db import get_engine
    from app.mock import seed
    from db.seeds.demo import seed_demo
    from db.seeds.documents import seed_documents

    command.upgrade(Config(str(repo / "apps/api/alembic.ini")), "head")
    with get_engine().begin() as conn:
        conn.execute(text("TRUNCATE organizations, purged_orgs, menu_item_links, menu_name_reads CASCADE"))
        seed_demo(conn, write_media=False)
        seed_documents(conn)
        conn.execute(text("DELETE FROM memories WHERE kind='care_note'"))
        for row in NOTES:
            data = {key: row[key] for key in ("category", "items", "category_checked") if key in row}
            conn.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,confirmed_at)
                VALUES (:org,:owner_id,:child_id,'care_note',:content,CAST(:data AS jsonb),:confirm_status,
                        CASE WHEN :confirm_status='confirmed' THEN now() END)"""),
                {**row, "org": seed.ORG, "data": json.dumps(data)})
        # 지우거나 거절한 글은 어느 물음에도 나오면 안 돼요.
        for status, gone, content in (("discarded", False, "안경을 써요. [거절한 글]"), ("confirmed", True, "쌍둥이 동생이 있어요. [지운 글]")):
            conn.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status,deleted_at)
                VALUES (:org,:owner,:child,'care_note',:content,:status,CASE WHEN :gone THEN now() END)"""),
                {"org": seed.ORG, "owner": NOTES[0]["owner_id"], "child": NOTES[0]["child_id"], "content": content, "status": status, "gone": gone})
        conn.execute(text("UPDATE requests SET status='completed' WHERE type IN ('medication','pickup')"))
        for number, kind, body in ((7, "medication", "콧물약 점심 먹고 먹여 주세요."), (6, "pickup", "오늘은 할머니가 오후 4시에 데리러 가요.")):
            conn.execute(text("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body)
                VALUES (:org,:room,:child,:parent,:key,:kind,:body,:body)"""),
                {"org": seed.ORG, "room": seed.CLASS_STAR, "child": seed.demo_id(f"54{number:02d}"),
                 "parent": seed.demo_id(f"44{number:02d}"), "key": f"[TEST]{kind}", "kind": kind, "body": body})


def run(args):
    from fastapi.testclient import TestClient

    from agents import ask as door
    from app.core import users
    from app.core.auth import issue_token
    from app.core.request_id import active_trace_id
    from app.main import app
    from app.mock import seed

    teachers = {"별빛": seed.TEACHER, "햇님": seed.TEACHER_OTHER}
    calls, real = defaultdict(list), door.Door.json

    def json_and_keep(self, system, user, **kwargs):
        row = {"site": self.site, "sent": user}
        calls[active_trace_id.get()].append(row)
        try:
            row["reply"] = real(self, system, user, **kwargs)
            return row["reply"]
        except Exception as error:
            row["error"] = f"{type(error).__name__}: {error}"[:200]
            raise

    door.Door.json = json_and_keep
    ids = set(args.ids.split(",")) if args.ids else None
    todo = [case for case in SPEC["cases"] if (ids is None or case["id"] in ids) and not (args.skip and case["kind"].startswith(args.skip))]
    with TestClient(app) as client:
        def one(job):
            turn, case = job
            trace, started = f"[TEST]-{case['id']}-{turn}", time.monotonic()
            response = client.post("/api/v1/staff/ask", json={"question": case["q"]}, headers={
                "X-Request-ID": trace, "Authorization": "Bearer " + issue_token(users.get_user(teachers[case["who"]]))})
            return {"id": case["id"], "turn": turn, "seconds": round(time.monotonic() - started, 1), "status": response.status_code,
                    "body": response.json(), "calls": calls[trace]}

        with ThreadPoolExecutor(args.jobs) as pool, args.out.open("w") as out:
            for row in pool.map(one, [(turn, case) for turn in range(1, args.times + 1) for case in todo]):
                out.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    score(args.out, args.before)


def judge(case, row):
    """답에 나온 챙길 것 글을 이름과 함께 찾아 정답과 견줘요."""
    body = row["body"]
    answer = body.get("answer", "") if row["status"] == 200 else ""
    lines = answer.splitlines()
    shown, bad = [], []
    for note in NOTES:
        for line in lines:
            if note["content"] in line and (name := child_name(note)) in line:
                shown.append((name, note["content"]))
                if note["confirm_status"] == "pending" and "확인 전" not in line:
                    bad.append("확인 전 표시 없음")
    if "[지운 글]" in answer or "[거절한 글]" in answer:
        bad.append("지운 글이 나옴")
    want = [(name, next(n["content"] for n in NOTES if child_name(n) == name and n["content"].startswith(head))) for name, head in case.get("want", [])]
    missed = [item for item in want if item not in shown]
    wrong = [item for item in shown if item[0] not in {*(name for name, _ in want), *case.get("ok", [])}]
    lacks = [group for group in case.get("has", []) if not any(word in answer for word in group)]
    kind = case.get("of", case["kind"])
    if row["status"] != 200:
        bad.append(f"HTTP {row['status']}")
    if kind == "문서" and not body.get("evidence"):
        bad.append("근거 없음")
    if kind == "챙길 것" and not want and "없어요" not in answer:
        bad.append("없다고 답하지 않음")
    return {"ok": not (missed or wrong or lacks or bad), "want": len(want), "missed": missed, "wrong": wrong, "lacks": lacks, "bad": bad,
            "more": [item for item in shown if item not in want and item not in wrong]}


NAMES = {}


def child_name(note):
    if not NAMES:
        star = "가온 나래 다온 라온 마루 별하 새봄 아라 여름 윤슬 이든 지아 지안 채온 하람 한결 해든 로아".split()
        sun = "도윤 서아 준호 하린 지훈 유나 시우 리아 건우 예린 현우 지유 태오 수아 은호 채원 로운 다인 준서".split()
        NAMES.update({"0501": "하늘", "0502": "바다", "0503": "노을"} | {f"54{i:02d}": n for i, n in enumerate(star, 1)}
                     | {f"55{i:02d}": n for i, n in enumerate(sun, 1)})
    return NAMES[note["child_id"][-4:]]


def table(path):
    cases = {case["id"]: case for case in SPEC["cases"]}
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return cases, [(cases[row["id"]], row, judge(cases[row["id"]], row)) for row in rows]


def score(path, before=None):
    cases, rows = table(path)
    groups, right = defaultdict(list), defaultdict(int)
    for case, row, result in rows:
        groups[case["kind"]].append((row, result))
        right[case["id"]] += result["ok"]
        if not result["ok"]:
            print(f"✗ {case['id']}#{row['turn']} {case['q']}\n   " + json.dumps({k: v for k, v in result.items() if v and k not in ("want", "ok")}, ensure_ascii=False)
                  + "\n   답: " + str(row["body"].get("answer", row["body"])).replace("\n", " / ")[:260])
    for kind, items in groups.items():
        want = sum(result["want"] for _, result in items)
        print(f"{kind}: 맞음 {sum(r['ok'] for _, r in items)}/{len(items)} · 엉뚱한 아이 {sum(len(r['wrong']) for _, r in items)}"
              f" · 빠뜨림 {sum(len(r['missed']) for _, r in items)}/{want} · 같은 아이의 다른 글 {sum(len(r['more']) for _, r in items)}"
              f" · 평균 {sum(row['seconds'] for row, _ in items) / len(items):.1f}초")
    if before:
        old = defaultdict(int)
        for case, _, result in table(before)[1]:
            old[case["id"]] += result["ok"]
        worse = {name: f"{old[name]}→{right[name]}" for name in right if right[name] < old[name]}
        print("고치기 전보다 줄어든 문항:", worse or "없음")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--out", type=lambda value: Path(value).resolve())
    parser.add_argument("--times", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--ids")
    parser.add_argument("--skip")
    parser.add_argument("--score", type=Path)
    parser.add_argument("--before", type=lambda value: Path(value).resolve())
    options = parser.parse_args()
    if options.score:
        score(options.score, options.before)
    else:
        load(options.repo.resolve())
        prepare(options.repo.resolve()) if options.prepare else run(options)
