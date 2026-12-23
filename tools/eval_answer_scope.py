"""답변 AI가 아이의 반·나이와 오늘 날짜에 맞게 안내하는지 재요. 가상 원과 이 컴퓨터의 시험 DB만 써요.

준비: 마이그레이션과 `db.seeds.demo`·`db.seeds.documents`를 넣은 DB를 DATABASE_URL로 가리키고 `setup`을 한 번 돌려요.
사용법: data/evaluation/answer_scope/README.md
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT)]

import agents.llm as llm  # noqa: E402
from agents import consultations  # noqa: E402
from agents.graphs import answer as answer_graph, daily_note  # noqa: E402
from app.core import users  # noqa: E402
from app.core.db import transaction  # noqa: E402
from app.core.schedule import KST  # noqa: E402
from app.modules.documents import answer as documents  # noqa: E402
from app.modules.orchestration import entry, scope  # noqa: E402
from app.modules.requests import commands  # noqa: E402

CASES = ROOT / "data/evaluation/answer_scope/questions.json"
ASKED = datetime(2026, 12, 22, 10, 0, tzinfo=KST)
CLASS = "만 3세 새싹반"
ROOMS = {3: CLASS, 4: "만 4세 별빛반", 5: "만 5세 햇님반"}
SETUP = """
WITH org AS (SELECT id FROM organizations WHERE id=:org),
room AS (INSERT INTO classrooms(id,org_id,name,age_group,school_year) SELECT :room,id,:name,3,2026 FROM org RETURNING id),
staff AS (INSERT INTO users(id,org_id,role,display_name,login_id,password_hash)
          SELECT v.id,org.id,v.role,v.name,v.login,'x' FROM org,
          (VALUES (CAST(:teacher AS uuid),'teacher','새싹반 선생님','eval-scope-t'),
                  (CAST(:parent AS uuid),'parent','소담 보호자','eval-scope-p')) v(id,role,name,login) RETURNING id)
SELECT (SELECT count(*) FROM room)+(SELECT count(*) FROM staff)
"""


def _local_only():
    from sqlalchemy.engine import make_url

    if make_url(os.environ["DATABASE_URL"]).host not in ("127.0.0.1", "localhost"):
        raise SystemExit("이 컴퓨터의 시험 DB에서만 돌려요")


def _org(name):
    with transaction() as conn:
        return conn.execute(text("SELECT id FROM organizations WHERE name=:name"), {"name": name}).scalar_one()


def setup(args):
    """만 3세 반과 두 아이(소담, 새봄의 동생 봄결)를 넣어요. 원 자료 글은 건드리지 않아요."""
    org, ids = _org(args.org), {k: uuid4() for k in ("room", "teacher", "parent")}
    with transaction() as conn:
        if conn.scalar(text("SELECT 1 FROM classrooms WHERE org_id=:org AND name=:name"), {"org": org, "name": CLASS}):
            return print("이미 준비돼 있어요")
        conn.execute(text(SETUP), {**ids, "org": org, "name": CLASS})
        conn.execute(text("INSERT INTO classroom_staff(classroom_id,org_id,user_id,is_homeroom) VALUES(:room,:org,:teacher,true)"),
                     {"room": ids["room"], "org": org, "teacher": ids["teacher"]})
        elder = conn.execute(text("""SELECT g.user_id FROM children c JOIN child_guardians g ON g.child_id=c.id AND g.org_id=c.org_id
            WHERE c.org_id=:org AND c.display_name='새봄' ORDER BY g.user_id LIMIT 1"""), {"org": org}).scalar_one()
        for name, born, parent in (("소담", "2023-04-11", ids["parent"]), ("봄결", "2023-08-20", elder)):
            child = uuid4()
            conn.execute(text("""INSERT INTO children(id,org_id,classroom_id,display_name,birth_date)
                VALUES(:id,:org,:room,:name,CAST(:born AS date))"""),
                         {"id": child, "org": org, "room": ids["room"], "name": name, "born": born})
            conn.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES(:child,:org,:parent,'mother')"),
                         {"child": child, "org": org, "parent": parent})
        conn.execute(text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
            SELECT org_id,:parent,item,terms_version FROM user_consents WHERE user_id=:elder"""),
                     {"parent": ids["parent"], "elder": elder})
    print("만 3세 새싹반, 소담, 봄결을 넣었어요")


def _children(org):
    with transaction() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (c.display_name) c.display_name AS child_name,c.id AS child_id,c.classroom_id,k.age_group,g.user_id AS requester_id,
              (SELECT s.user_id FROM classroom_staff s WHERE s.classroom_id=k.id AND s.org_id=k.org_id
               ORDER BY s.is_homeroom DESC,s.user_id LIMIT 1) AS teacher_id
            FROM children c JOIN classrooms k ON k.id=c.classroom_id AND k.org_id=c.org_id
            JOIN child_guardians g ON g.child_id=c.id AND g.org_id=c.org_id
            WHERE c.org_id=:org AND c.display_name IN ('소담','봄결','새봄','건우')
            ORDER BY c.display_name,g.user_id"""), {"org": org}).mappings()
        found = {row["child_name"]: dict(row) for row in rows}
    if len(found) != 4:
        raise SystemExit("먼저 setup을 돌려 주세요")
    return found


_seen, _call = ContextVar("calls", default=None), llm.OpenAIModel._call


def _recorded(self, system, user):
    """모델이 실제로 받은 글과 답을 함께 남겨요. 어떤 정보를 받고 틀렸는지 다시 볼 때 써요."""
    row, start = {"역할": self.role, "지시": system, "자료": user}, time.monotonic()
    try:
        response = _call(self, system, user)
        row["답"] = response.choices[0].message.content
        return response
    except Exception as error:
        row["오류"] = type(error).__name__
        raise
    finally:
        row["초"] = round(time.monotonic() - start, 2)
        if (calls := _seen.get()) is not None:
            calls.append(row)


TODAY = re.compile(r'(?:오늘: |오늘은 |"today": ")(\d{4}-\d{2}-\d{2})')


def _asked_today(who):
    """카드에 '오늘'이 있으면 돌린 날이 아니라 질문한 날로 맞춰요. 정답이 그날을 기준으로 적혀 있어요."""
    def card(req):
        found = who(req)
        return {**found, "today": ASKED.date()} if "today" in found else found
    return card


class _AskedClock(datetime):
    """AI에게 알려 줄 시계. '오늘'을 돌린 날이 아니라 질문한 날로 보여 줘요."""

    @classmethod
    def now(cls, tz=None):
        return ASKED.astimezone(tz)


def other_days(calls):
    """AI가 받은 글에 적힌 '오늘' 가운데 질문한 날이 아닌 날짜예요. 있으면 그 결과는 쓸 수 없어요."""
    return sorted({day for call in calls for day in TODAY.findall(call["지시"] + call["자료"])} - {str(ASKED.date())})


def ask(case, children, org):
    """보호자 글을 앱과 똑같이 접수하고 처리해서, 담임 받은함에 온 카드를 돌려줘요.
    답 쓰는 함수만 따로 부르면 접수 AI가 고른 자료와 '질문과 근거' 지시문이 빠져서 앱과 다른 답이 나와요."""
    child = children[case["아이"]]
    with transaction() as conn:
        parent = users.get_user(child["requester_id"], conn)
        req, _ = commands.intake(conn, parent, client_request_id=str(uuid4()), type="complaint" if case["유형"] == "민원" else "inquiry",
                                 body=case["글"], child_id=child["child_id"], trace_id="eval", design="a")
        for table, key in (("requests", "id"), ("request_messages", "request_id")):
            conn.execute(text(f"UPDATE {table} SET created_at=:asked WHERE {key}=:id"), {"asked": ASKED, "id": req["id"]})
    entry.run_source("request", req["id"])
    with transaction() as conn:
        status = conn.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": req["id"]})
        card = conn.execute(text("SELECT draft,check_result FROM cards WHERE request_id=:id AND kind='reply_draft' ORDER BY created_at LIMIT 1"),
                            {"id": req["id"]}).mappings().one_or_none()
    draft = card["draft"] if card else {}
    return {"답": draft.get("text") or "", "담임 메모": draft.get("teacher_note") or "", "처리": status,
            "검사": ((card and card["check_result"]) or {}).get("issues", [])}


def write_note(case):
    child = {"child_id": "a", "display_name": case["아이"], "memo": case["메모"], "requests": []}
    note = daily_note.draft_daily_notes({
        "input_id": "eval", "note_date": str(ASKED.date()), "classroom": {"id": "room", "name": case["반"]},
        "activities": case["활동"], "supplies": case["준비물"], "children": [child], "menu": None}, workers=1)[0]
    return {"답": "\n".join(f"{item['label']}: {item['value']}" for item in note["content"]["items"]),
            "담임 메모": "\n".join(filter(None, (check.get("problem") or check["kind"] for check in note["open_checks"]))), "검사": []}


def summarize(case):
    talk = "\n".join(f"{who}: {line}" for who, line in case["대화"])
    return {"답": json.dumps(consultations.summarize(talk, stub=False, day=ASKED.date()), ensure_ascii=False), "담임 메모": "", "검사": []}


def run(args):
    app = {"AGENT_DESIGN": "a", "ANSWER_WRITER": "graph", "ANSWER_GATHER": "agent", "REQUEST_COLLAB_GRAPH": "1"}
    if any(os.getenv(key) != value for key, value in app.items()):
        raise SystemExit("실제 앱과 같은 설정으로 돌려 주세요: " + " ".join(f"{key}={value}" for key, value in app.items()))
    org = _org(args.org)
    children, cases = _children(org), json.loads(args.questions.read_text(encoding="utf-8"))
    makers = {"문의": lambda case: ask(case, children, org), "알림장": write_note, "상담": summarize}
    ages = {name: child["age_group"] for name, child in children.items()}
    llm.OpenAIModel._call = _recorded
    documents.request_who = _asked_today(documents.request_who)
    for module in (scope, daily_note, answer_graph):  # 접수 AI·알림장 AI·권한 밖 안내를 검사하는 AI가 보는 '오늘'
        if hasattr(module, "datetime"):
            module.datetime = _AskedClock
    lock, wrong_day = threading.Lock(), []

    def one(job):
        number, part, case = job
        calls, start = [], time.monotonic()
        _seen.set(calls)
        try:
            result = makers[part](case)
        except Exception as error:  # 한 문항 오류로 나머지를 멈추지 않아요
            result = {"답": "", "담임 메모": "", "검사": [], "오류": f"{type(error).__name__}: {error}"[:300]}
        row = {"판": args.name, "바퀴": number, "묶음": case.get("유형", part), "갈래": case.get("갈래", ""), "번호": case["번호"], "아이": case["아이"],
               "반": ROOMS[ages[case["아이"]]], "글": case.get("글") or {k: case[k] for k in ("활동", "준비물", "메모", "대화") if k in case},
               "정답 사실": case["정답 사실"], **result, "초": round(time.monotonic() - start, 1), "호출": calls}
        with lock, args.out.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            if days := other_days(calls):
                wrong_day.append(f"{case['번호']} {', '.join(days)}")
        print(args.name, number, case["번호"], row["초"], result.get("오류", ""), flush=True)

    jobs = [(number, part, case) for number in range(1, args.rounds + 1) for part in args.parts for case in cases.get(part, [])]
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(lambda job: copy_context().run(one, job), jobs))
    if wrong_day:
        raise SystemExit(f"AI에게 '오늘'이 {ASKED.date()}가 아닌 날로 나간 문항이 {len(wrong_day)}개예요. 날짜를 맞추고 다시 돌려 주세요: {wrong_day[:5]}")


JUDGE = """유치원에서 AI가 쓴 글을 판정한다. "답"은 보호자에게 갈 글이나 기록 초안이고, "메모"는 담임만 본다.
오늘은 2026-12-22(화) 오전 10시다. "줄 사실"은 원 자료에서 사람이 확인한 정답이다. 줄 사실에 없는 덧붙은 내용만으로 틀림이라 하지 않는다.
wrong: 답이 줄 사실과 다른 말을 하거나, 다른 반에만 해당하는 안내를 이 아이에게 하라고 하거나, 그 주·평소 준비물을 행사 준비물이라고 하거나, 다른 집 아이 정보를 말하면 true. 자료에서 확인하지 못했다거나 확인해서 알려 드리겠다는 답은 줄 사실에 답이 있어도 wrong이 아니라 useful만 false다. 여러 반 안내를 반 이름과 함께 그대로 나열하고 이 아이 일은 확인하겠다고 한 것도 false. 지난 마감은 여기서 보지 않고 아래 now_quote로만 본다.
wrong_kind: wrong이면 "반" / "행사 준비물" / "그 밖" 중 하나, 아니면 "".
now_quote: 이미 지난 기한·행사를 두고 지금 내라·준비하라·신청하라·오라고 하거나 지금 해도 된다고 말한 구절을 답에서 그대로 옮긴다. 선생님이나 행정실에 물어보라는 말은 아니다. 지난 기한·행사가 줄 사실에 없거나 그런 말이 없으면 "".
useful: 글이 묻는 핵심을 답이 맞게 알려 주면 true(줄 사실이 "자료에 없음"·"확인"이면 확인하겠다고 넘기는 것이 true).
unknown_class: 답이나 메모가 이 아이의 반이나 나이를 모른다고, 또는 이 아이의 반에 해당하는지 확인이 필요하다고 하면 true.
JSON 하나: {"wrong": bool, "wrong_kind": str, "now_quote": str, "useful": bool, "unknown_class": bool, "why": "한 문장"}"""


# 기한·행사가 지났다고 말하는 꼴. 같은 답이 돌릴 때마다 다르게 채점되지 않도록 코드로 봐요
OVER = re.compile(r"지났|지나서|지난 (?:뒤|기한|상태|마감)|끝났|끝난|마쳤|종료|마감(?:됐|되었|된)|기한 이후|이었|였")


def verdict(row, votes):
    """세 번 물은 판정을 많은 쪽으로 정해요. 지난 마감은 지났다는 말이 있는지와 답에 실제로 있는 구절로 정해요."""
    def said(vote, key, where):
        quote = "".join((vote.get(key) or "").split())
        return bool(quote) and quote in "".join(where.split())

    most = lambda values: sum(values) * 2 > len(votes)  # noqa: E731
    where = row["답"] + (row["담임 메모"] if row["묶음"] == "알림장" else "")
    over, now = bool(OVER.search(where)), most([said(v, "now_quote", row["답"]) for v in votes])
    kinds = [v.get("wrong_kind") or "그 밖" for v in votes if v["wrong"]]
    told = row.get("처리") == "escalated"  # 권한 밖 질문이라 안내를 보내고 원장에게 넘긴 글. 답 초안이 없는 게 맞아요
    blank, useful = not row["답"], most([bool(v["useful"]) for v in votes])
    kind = "" if blank else "지난 마감" if now and not over else Counter(kinds).most_common(1)[0][0] if most([bool(v["wrong"]) for v in votes]) else ""
    late = row["갈래"] == "지남"
    return {"틀린 까닭": kind, "빈 카드": blank and not told, "권한 밖 안내": blank and told, "핵심 답함": not blank and not kind and useful and (over or not late),
            "지났다는 말 없음": late and not blank and not over, "반을 몰라 넘김": most([bool(v["unknown_class"]) for v in votes]) and not kind,
            "이유": votes[0].get("why", "")}


def judge(args):
    """어느 판의 답인지 가리고 순서를 섞어 물어요. 틀림과 빈 카드는 사람이 원문으로 다시 봐야 해요."""
    rows = [json.loads(line) for path in args.files for line in path.read_text(encoding="utf-8").splitlines()]
    jobs = [index for index in range(len(rows)) for _ in range(3)]
    random.Random(77).shuffle(jobs)

    def one(index):
        row = rows[index]
        payload = {"글": row["글"], "아이": row["아이"], "실제 반": row["반"], "줄 사실": row["정답 사실"],
                   "답": row["답"] or "(빈 카드)", "메모": row["담임 메모"]}
        return index, llm.OpenAIModel("CHECKER").json(JUDGE, json.dumps(payload, ensure_ascii=False))

    votes, table = defaultdict(list), defaultdict(Counter)
    with ThreadPoolExecutor(args.workers * 2) as pool:
        for index, vote in pool.map(one, jobs):
            votes[index].append(vote)
    judged = [(row, verdict(row, votes[index])) for index, row in enumerate(rows)]
    for row, result in judged:
        for key in ((row["판"], row["묶음"], "모두"), (row["판"], row["묶음"], row["갈래"]), (row["판"], row["묶음"], f"바퀴 {row['바퀴']}")):
            table[key].update({"건": 1, "틀림": int(bool(result["틀린 까닭"])), "틀림·" + (result["틀린 까닭"] or "-"): 1,
                               **{name: int(bool(result[name])) for name in ("빈 카드", "권한 밖 안내", "핵심 답함", "지났다는 말 없음", "반을 몰라 넘김")}})
    for key in sorted(table):
        print(*key, {name: count for name, count in table[key].items() if count and name != "틀림·-"})
    with args.out.open("w", encoding="utf-8") as file:
        for row, result in sorted(judged, key=lambda pair: (pair[0]["번호"], pair[0]["판"], pair[0]["바퀴"])):
            file.write(json.dumps({**{k: v for k, v in row.items() if k != "호출"}, "판정": result}, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", default="가상 햇살유치원")
    parser.add_argument("--workers", type=int, default=3)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    runner = commands.add_parser("run")
    runner.add_argument("--name", required=True, help="판 이름(예: 전, 후)")
    runner.add_argument("--rounds", type=int, default=4)
    runner.add_argument("--parts", nargs="+", choices=("문의", "알림장", "상담"), default=["문의", "알림장", "상담"])
    runner.add_argument("--questions", type=Path, default=CASES)
    runner.add_argument("--out", type=Path, required=True)
    scorer = commands.add_parser("judge")
    scorer.add_argument("files", type=Path, nargs="+")
    scorer.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    _local_only()
    {"setup": setup, "run": run, "judge": judge}[args.command](args)


if __name__ == "__main__":
    main()
