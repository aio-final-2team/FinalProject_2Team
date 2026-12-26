"""[TEST] 실제 감독·작성·검사 AI로, 답을 기다리며 이어 쓴 글의 앞 질문이 남는지 재요. 재는 법은 README.md."""
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import llm
from app.core import users
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_cards import BASE, auth

GUIDE = ("[TEST] 겨울 안내. 현장학습은 12월 30일 오전 9시에 출발하고 준비물은 물통과 여벌 옷이에요. "
         "겨울방학은 12월 31일부터 1월 4일까지예요. 방학 중 돌봄은 행정실에 신청해요. "
         "현장학습 날은 원에서 도시락을 준비해서 집에서 싸 오지 않아도 돼요. 개학날 실내화를 챙겨 주세요.")
TRIP = "[TEST] 현장학습 준비물이 뭐예요?"
# 원비는 안내문에 없어요. 시험 표시는 문장 안에 둬요. 맨 앞에 두면 AI가 인용에서 빼서 두 질문이 나뉘지 않아요
VACATION, FEE = "방학은 [TEST] 언제부터예요?", "1월 원비는 언제까지 내면 돼요?"
SHOES = "[TEST] 개학날 실내화 챙겨야 하나요?"
FEVER = "[TEST] 우리 아이 오늘 해열제 먹었나요?"
LUNCH = "[TEST] 현장학습 날 도시락 싸야 하나요?"
THANKS = "[TEST] 네 감사합니다"
MEET = "[TEST] 다음 주에 상담도 하고 싶어요"
# 글 | "run" = AI가 나누고 초안을 만듦 | ("answer", 낱말) = 선생님이 그 질문의 카드에 답을 보냄. front = 남아야 하는 앞 질문의 낱말
SCENES = {
    "1_감사": dict(steps=[TRIP, "run", THANKS, "run"], front=("준비물",)),
    "2_상담": dict(steps=[TRIP, "run", MEET, "run"], front=("준비물",)),
    "3_반만답한뒤": dict(steps=[f"{VACATION} {FEE}", "run", ("answer", "언제부터"), SHOES, "run", THANKS, "run"],
                  front=("원비", "실내화")),
    "4_민감질문": dict(steps=[TRIP, "run", ("answer", "준비물"), FEVER, LUNCH, "run"], front=("해열제",)),
    "5_대조": dict(steps=[TRIP, "run", ("answer", "준비물"), SHOES, "run"], front=("실내화",)),
}


def _items(engine, rid):
    """마지막 판의 항목. 원문 조각과 분류, 아직 열려 있는 카드를 함께 봐요."""
    with engine.connect() as conn:
        body = "\n".join(m["body"] for m in commands.messages(conn, seed.ORG, rid))
        rows = conn.execute(text("""
            SELECT d.input_version,d.seq,d.work_type,d.evidence_start AS a,d.evidence_end AS b,r.kind,c.id,c.version,c.status,c.draft,
                   (SELECT e.detail->'flags' FROM events e WHERE e.request_id=:rid AND e.action='assigned'
                    AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags' ORDER BY e.id DESC LIMIT 1) AS flags
            FROM agent_dispatch d LEFT JOIN agent_reviews r ON r.dispatch_id=d.id LEFT JOIN cards c ON c.id=r.card_id
            WHERE d.incident_id=:rid AND d.seq IS NOT NULL ORDER BY d.input_version,d.seq,r.id
        """), dict(rid=rid)).mappings().all()
    last = max((r["input_version"] for r in rows), default=0)
    return [dict(r, id=str(r["id"]), text=body[slice(r["a"], r["b"])]) for r in rows if r["input_version"] == last]


@pytest.mark.parametrize("n", range(int(os.getenv("RUNS", "3"))))
@pytest.mark.parametrize("scene", SCENES)
def test_measure(db_client, seeded_db, monkeypatch, scene, n):
    calls, real = [], llm.OpenAIModel.json

    def record(self, system, user):
        call = dict(role=self.role, user=json.loads(user))
        calls.append(call)
        try:
            call["answer"] = real(self, system, user)
            return call["answer"]
        except Exception as error:
            call["error"] = type(error).__name__
            raise
    monkeypatch.setattr(llm.OpenAIModel, "json", record)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    upload(GUIDE)
    rid = None
    for step in SCENES[scene]["steps"]:
        if step == "run":
            with seeded_db.connect() as conn:
                waiting = [r["id"] for r in dispatches(conn, rid) if r["seq"] is None and r["status"] == "open"]
            for key in waiting:
                entry.run_dispatch(key)
        elif isinstance(step, tuple):
            card = next(i for i in _items(seeded_db, rid) if step[1] in i["text"] and i["status"] in ("pending", "in_review"))
            sent = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
                version=card["version"], decision="edit_approve", edited_content={"text": "[TEST] 안내문대로예요."}))
            assert sent.status_code == 200, sent.text
            if scene.startswith("3"):  # 남은 질문이 있어야 반만 답한 글이에요
                assert sent.json()["request"]["status"] == "awaiting_review"
        elif rid is None:
            with seeded_db.begin() as conn:
                rid = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD, body=step,
                                      client_request_id=str(uuid4()), trace_id="[TEST]", design="a")[0]["id"]
        else:
            assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                                  json={"body": step}).status_code == 201
    items, fronts, asked = _items(seeded_db, rid), SCENES[scene]["front"], SCENES[scene]["steps"][-2]
    mine = {f: [i for i in items if f in i["text"] and i["kind"] == "reply_draft" and i["status"] in ("pending", "in_review")]
            for f in fronts}
    row = dict(scene=scene, n=n + 1, front_kept=all(mine.values()), own_card=all(any(asked not in i["text"] for i in m) for m in mine.values()),
               sensitive=[(i["flags"] or {}).get("child_info") for m in mine.values() for i in m],
               leaked=sum(f in json.dumps(c["user"], ensure_ascii=False) for f in fronts for c in calls if c["role"] != "SUPERVISOR"),
               items=items, calls=calls)
    with open(os.environ["OUT"], "a") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
