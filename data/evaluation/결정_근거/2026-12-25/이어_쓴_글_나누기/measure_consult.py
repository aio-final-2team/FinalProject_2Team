"""[TEST] 상담 요청에 이어 쓴 글 두 장면을 실제 감독 AI로 재요. 재는 법은 README.md."""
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
from tests.integration.db.test_cards import BASE, auth

SCENES = {"1_시간카드뒤_감사": ("[TEST] 다음 주 화요일 오후에 상담하고 싶어요.", "네 감사합니다"),
          "2_옆반상담뒤_희망": ("[TEST] 옆 반 선생님과 상담하고 싶어요.", "화요일 오후 2시에 가능해요.")}

def cards(engine, rid):
    with engine.connect() as c:
        return [dict(kind=r.kind, status=r.status, slots=r.n, reason=((r.check_result or {}).get("issues") or [{}])[0].get("problem")) for r in c.execute(text("""select k.kind,k.status,k.check_result,
            (select count(*) from consultation_slots s where s.card_id=k.id and s.status='proposed') n from cards k where k.request_id=:r and k.status in ('pending','in_review','unassigned') order by k.created_at"""), dict(r=rid))]

@pytest.mark.parametrize("n", range(int(os.getenv("RUNS", "3"))))
@pytest.mark.parametrize("scene", SCENES)
def test_measure(db_client, seeded_db, monkeypatch, scene, n):
    calls, real = [], llm.OpenAIModel.json
    def record(self, system, user):
        call = dict(role=self.role); calls.append(call)
        call["answer"] = real(self, system, user); return call["answer"]
    monkeypatch.setattr(llm.OpenAIModel, "json", record)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    first, second = SCENES[scene]
    with seeded_db.begin() as conn:
        rid = commands.intake(conn, users.get_user(seed.PARENT), type="consultation", child_id=seed.CHILD, body=first,
                              client_request_id=str(uuid4()), trace_id="[TEST]", design="a")[0]["id"]
    def run():
        with seeded_db.connect() as conn:
            waiting = [r["id"] for r in dispatches(conn, rid) if r["seq"] is None and r["status"] == "open"]
        for key in waiting: entry.run_dispatch(key)
        return cards(seeded_db, rid)
    a = run()
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": second}).status_code == 201
    k = len(calls); b = run()
    sup = [c for c in calls[k:] if "items" in (c.get("answer") or {})]
    with open(os.environ["OUT"], "a") as f:
        f.write(json.dumps(dict(scene=scene, n=n, first=a, last=b, calls=len(calls), whole=[{x: c["answer"].get(x) for x in ("out_of_scope_kind", "intent")} for c in sup],
                items=[[{x: i.get(x) for x in ("work_type", "quote", "out_of_scope_kind", "intent")} for i in c["answer"]["items"]] for c in sup]), ensure_ascii=False, default=str) + "\n")
