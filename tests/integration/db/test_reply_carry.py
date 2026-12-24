"""[TEST] 두 질문 중 하나만 답한 뒤 이어 물어도, 답 안 한 질문과 거기 붙은 원장 지시가 새 판에 남아요."""

from uuid import uuid4

from sqlalchemy import text

from app.core import users
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import model, run_all
from tests.integration.db.test_cards import BASE, auth

ORG = seed.ORG
VACATION, CARE = "[TEST] 방학 언제부터예요?", " 맞벌이라 그때 돌봄 되는지도요"
SHOES = "[TEST] 그럼 개학날 준비물 따로 있어요? 실내화 챙겨야되나"
INSTRUCTION = "[TEST] 방학 중 돌봄은 12/28~12/31 9~16시, 12/26까지 행정실에 신청해요"


class Planner:
    """감독 AI 대역. 실제 모델처럼 마지막 보호자 글의 업무만 나눠요."""

    def __init__(self, *quotes):
        self.quotes = quotes

    def json(self, system, user):
        return dict(risk_level="normal", topic_key="other", urgency="normal", intent="ask", child_info=None,
                    out_of_scope_kind=None, items=[dict(work_type="inquiry", quote=q, risk_level="normal", intent="ask",
                                                        child_info=None, out_of_scope_kind=None) for q in self.quotes])


def _open_cards(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT c.id,c.version,d.id AS dispatch_id,d.evidence_start,d.evidence_end FROM cards c
            JOIN agent_reviews r ON (r.org_id,r.card_id)=(c.org_id,c.id) JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE c.request_id=:rid AND c.kind='reply_draft' AND c.status IN ('pending','in_review','unassigned')
            ORDER BY d.evidence_start
        """), dict(rid=rid)).mappings().all()


def _detail(client, cid):
    return client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()


def _write(data):
    """작성 AI 대역. 원장님 지시가 근거로 오면 그걸 인용해 답하고, 없으면 근거 없음으로 비워요."""
    told = [c for c in data["chunks"] if c.get("source") == "staff_instruction"]
    if not told:
        return dict(text="", evidence=[], no_evidence=True)
    entry = {k: told[0][k] for k in ("source", "approval_id", "instruction_date")}
    return dict(text="[TEST] 방학 중 돌봄은 12/28~12/31 9~16시예요.", no_evidence=False,
                evidence=[dict(entry, quote=told[0]["quote"])])


def test_unanswered_question_and_instruction_survive_follow_up(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(seeded_db, rid, Planner(VACATION, CARE.strip()))
    vacation, care = _open_cards(seeded_db, rid)
    sent = decide(db_client, vacation["id"], "edit_approve", vacation["version"],
                  edited_content={"text": "[TEST] 12/26부터 방학이에요. 돌봄은 확인해서 따로 알려 드릴게요."})
    assert sent.status_code == 200, sent.text
    report = decide(db_client, care["id"], "escalate", care["version"]).json()["next_card_id"]
    told = db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=1, instruction=INSTRUCTION))
    assert told.status_code == 200, told.text
    assert _detail(db_client, care["id"])["director_instruction"]["text"] == INSTRUCTION

    asked = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": SHOES})
    assert asked.status_code == 201, asked.text
    run_all(seeded_db, rid, Planner(SHOES))

    # 돌봄 질문은 새 판에서도 할 일로 남고, 원장 지시가 그 카드에 그대로 보여요.
    carried, shoes = _open_cards(seeded_db, rid)
    assert (carried["evidence_start"], carried["evidence_end"]) == (care["evidence_start"], care["evidence_end"])
    with seeded_db.connect() as conn:
        flags = [conn.scalar(text("""SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
                                     AND detail->>'dispatch_id'=:key"""), dict(rid=rid, key=str(row["dispatch_id"])))
                 for row in (care, carried)]
    assert flags[0] == flags[1]  # 옛 판의 분류(민감한 질문인지 등)를 그대로 이어 받아요
    detail = _detail(db_client, carried["id"])
    assert detail["director_instruction"]["text"] == INSTRUCTION
    # 이어 받은 돌봄 초안은 원장님 지시를 근거로 써요(근거 칸에 '원장님 지시'로 보여요).
    assert "12/28" in detail["card"]["draft"]["text"] and "no_evidence" not in detail["warnings"]
    assert [e["location"] for e in detail["evidence"]] == ["원장님 지시"]
    assert _detail(db_client, shoes["id"])["director_instruction"] is None

    # 실내화 답을 보내도 돌봄 질문은 같이 닫히지 않아요.
    sent = decide(db_client, shoes["id"], "edit_approve", shoes["version"], edited_content={"text": "[TEST] 실내화 챙겨 주세요."})
    assert sent.status_code == 200, sent.text
    assert sent.json()["request"]["status"] == "awaiting_review"
    with seeded_db.connect() as conn:
        assert cards.get_card(conn, ORG, carried["id"])["status"] == "pending"
        assert len([r for r in dispatches(conn, rid) if r["seq"] is None]) == 2


def test_instruction_stays_when_follow_up_comes_before_any_answer(db_client, seeded_db, monkeypatch):
    """답이 나가기 전에 이어 물으면 새 카드 하나가 대화 전체를 맡고, 원장님 지시도 그 카드로 이어져요."""
    model(monkeypatch, _write)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(seeded_db, rid, Planner(VACATION + CARE))
    first, = _open_cards(seeded_db, rid)
    report = decide(db_client, first["id"], "escalate", first["version"]).json()["next_card_id"]
    assert db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=1, instruction=INSTRUCTION)).status_code == 200
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": SHOES}).status_code == 201
    run_all(seeded_db, rid, Planner(SHOES))
    card, = _open_cards(seeded_db, rid)  # 옛 카드는 닫히고 새 카드 하나(전과 같아요)
    detail = _detail(db_client, card["id"])
    assert detail["director_instruction"]["text"] == INSTRUCTION
    assert [e["location"] for e in detail["evidence"]] == ["원장님 지시"]
