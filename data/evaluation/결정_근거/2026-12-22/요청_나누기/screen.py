"""[TEST] 글을 실제로 접수해 담임·원장 화면 목록(GET /staff/reviews·/cards)에 뜨는 것을 적는다. 분류는 실제 모델, 답 작성은 대역이다.

시험 DB가 있어야 하므로 tests/integration/db/test_screen.py로 복사해 저장소 최상위에서 돌린다:
  SCREEN_OUT=screen.jsonl SCREEN_LABEL=after OPENAI_API_KEY=... PYTHONPATH=.:apps/api python -m pytest tests/integration/db/test_screen.py
저장된 결과 채점: python screen.py
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

EVIDENCE = "data/evaluation/결정_근거/2026-12-22/요청_나누기"
TABS = ("", *("&filter=" + f for f in ("unassigned", "needs_review", "uncertain", "on_hold", "in_progress", "done")))


def test_screen(seeded_db, db_client, monkeypatch):
    from agents import llm
    from app.core import users
    from app.mock import seed
    from app.modules.requests import commands, complaints, runner
    from tests.integration.db.test_cards import BASE, auth

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setattr(complaints, "REPEAT_REPORT_AT", 10**6)  # 같은 아이로 계속 넣으므로 반복 민원 보고는 끈다
    real, calls = llm.OpenAIModel.json, []

    def model(self, system, user):
        if self.role != "SUPERVISOR":
            raise llm.ModelError("[TEST] 대역")
        calls.append(1)
        return real(self, system, user)

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    cases = json.loads(Path(EVIDENCE, "cases.json").read_text(encoding="utf-8"))

    def one(job):
        case, rep = job
        with seeded_db.begin() as connection:
            req, _ = commands.intake(connection, users.get_user(seed.PARENT), type=case["type"], child_id=seed.CHILD,
                                     body=case["body"], client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
        runner.run_request(req["id"])
        return case, rep, str(req["id"])

    def listed(user, path, tab=""):
        rows, page = [], 1
        while True:
            reply = db_client.get(f"{BASE}/{path}?page={page}&size=100{tab}", headers=auth(user))
            if reply.status_code != 200:
                return None
            rows += reply.json()["items"]
            if len(reply.json()["items"]) < 100:
                return rows
            page += 1

    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(one, [(c, n) for n in range(3) for c in cases]))
    assert len(calls) >= len(done), "모델을 부르지 못한 글이 있어요"
    reviews = listed(seed.TEACHER, "staff/reviews")
    cards = {user: [listed(user, "cards", tab) for tab in TABS] for user in (seed.TEACHER, seed.DIRECTOR)}
    with seeded_db.connect() as connection:
        urgent = set(map(str, connection.scalars(text("SELECT id FROM requests WHERE urgency='urgent'"))))
    with open(os.environ["SCREEN_OUT"], "a", encoding="utf-8") as out:
        for case, rep, rid in done:
            seen = {user: sorted({(c["id"], c["kind"]) for rows in tabs for c in rows or [] if c["request_id"] == rid})
                    for user, tabs in cards.items()}
            out.write(json.dumps(dict(
                label=os.environ["SCREEN_LABEL"], id=case["id"], rep=rep, urgent=rid in urgent,
                teacher_reviews=[r["target"]["work_type"] for r in reviews
                                 if r["target"]["source_id"] == rid and r["allowed_actions"]],
                teacher_cards=[kind for _, kind in seen[seed.TEACHER]],
                director_reports=sum(kind == "director_report" for _, kind in seen[seed.DIRECTOR]),
            ), ensure_ascii=False) + "\n")


def score():
    here = Path(__file__).parent
    cases = {c["id"]: c for c in json.loads((here / "cases.json").read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in (here / "screen.jsonl").read_text(encoding="utf-8").splitlines()]
    for label in dict.fromkeys(r["label"] for r in rows):
        for urgent in (True, False):
            some = [r for r in rows if r["label"] == label and r["urgent"] == urgent]
            other = [(r["id"], job, job in r["teacher_reviews"]) for r in some
                     for job in cases[r["id"]]["want"] if job != cases[r["id"]]["type"]]
            print(f"[TEST] {label} {'긴급' if urgent else '보통'} 글 {len(some)}: 함께 적은 업무가 담임에게 보임"
                  f" {sum(seen for *_, seen in other)}/{len(other)} · 원장이 열 수 있는 보고"
                  f" {sum(r['director_reports'] > 0 for r in some)} · 두 장 이상 {sum(r['director_reports'] > 1 for r in some)}"
                  f" · 안 보인 글 {sorted({(i, job) for i, job, seen in other if not seen})}")


if __name__ == "__main__":
    score()
