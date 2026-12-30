"""[TEST] 두 질문 중 하나만 답한 뒤 이어 물어도, 답 안 한 질문과 거기 붙은 원장 지시가 새 판에 남아요."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.llm import ModelError
from app.core import users
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.documents import reply_service as reply
from app.modules.orchestration import entry
from app.modules.requests import commands, supervisor
from app.modules.requests.events import record
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import EVENT, QUOTE, model, run_all, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_reply_owner_turn import _turn

ORG = seed.ORG
VACATION, CARE = "[TEST] 방학 언제부터예요?", " 맞벌이라 그때 돌봄 되는지도요"
SHOES = "[TEST] 그럼 개학날 준비물 따로 있어요? 실내화 챙겨야되나"
INSTRUCTION = "[TEST] 방학 중 돌봄은 12/28~12/31 9~16시, 12/26까지 행정실에 신청해요"


class Planner:
    """감독 AI 대역. 실제 모델처럼 마지막 보호자 글의 업무만 나눠요."""

    def __init__(self, *quotes, kind="inquiry"):
        self.quotes, self.kind = quotes, kind

    def json(self, system, user):
        return dict(risk_level="normal", topic_key="other", urgency="normal", intent="ask", child_info=None,
                    out_of_scope_kind=None, items=[dict(work_type=self.kind, quote=q, risk_level="normal", intent="ask",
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
    """작성 AI 대역. 자료에서 답을 찾지 못해 근거 없음으로 비워요."""
    return dict(text="", evidence=[], no_evidence=True)


def _spy(monkeypatch):
    """답 쓰기·답 검사 AI가 받은 글을 모아요."""
    seen, answer = [], reply._Model.json

    def respond(self, system, user):
        seen.append(system + user)
        return answer(self, system, user)
    monkeypatch.setattr(reply._Model, "json", respond)
    return seen


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_unanswered_question_and_instruction_survive_follow_up(db_client, seeded_db, monkeypatch, kind):
    upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
    model(monkeypatch, _write)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type=kind, child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(seeded_db, rid, Planner(VACATION, CARE.strip(), kind=kind))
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
    seen = _spy(monkeypatch)
    run_all(seeded_db, rid, Planner(SHOES, kind=kind))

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
    # 지시는 카드의 근거 칸에 '원장님 지시'로 보이기만 하고, 답을 쓰고 검사하는 AI에는 가지 않아요.
    assert any("돌봄 되는지도요" in text_ for text_ in seen) and not any("행정실" in text_ for text_ in seen)
    assert [(e["source_kind"], e["quote"]) for e in detail["evidence"]] == [("director_instruction", INSTRUCTION)]
    assert "no_evidence" in detail["warnings"]
    assert _detail(db_client, shoes["id"])["director_instruction"] is None

    # 실내화 답을 보내도 돌봄 질문은 같이 닫히지 않아요.
    sent = decide(db_client, shoes["id"], "edit_approve", shoes["version"], edited_content={"text": "[TEST] 실내화 챙겨 주세요."})
    assert sent.status_code == 200, sent.text
    assert sent.json()["request"]["status"] == "awaiting_review"
    with seeded_db.connect() as conn:
        assert cards.get_card(conn, ORG, carried["id"])["status"] == "pending"
        assert len([r for r in dispatches(conn, rid) if r["seq"] is None]) == 2


def test_instruction_stays_when_follow_up_comes_before_any_answer(db_client, seeded_db, monkeypatch):
    """답이 나가기 전에 이어 물어도 질문마다 카드가 있고, 원장님 지시는 그 질문의 새 카드에만 보여요."""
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
    card, shoes = _open_cards(seeded_db, rid)
    assert _span(card) == _span(first) and _detail(db_client, shoes["id"])["director_instruction"] is None
    detail = _detail(db_client, card["id"])
    assert detail["director_instruction"]["text"] == INSTRUCTION
    assert [e["location"] for e in detail["evidence"]] == ["원장님 지시"]


def test_note_left_on_a_reply_card_never_reaches_the_ai(db_client, seeded_db, monkeypatch):
    """원장이 답장 카드에 바로 남긴 말도 AI에는 가지 않고, 이어 물은 뒤의 새 카드에 그대로 보여요. AI 재점검도 막지 않아요."""
    upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
    model(monkeypatch, _write)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(seeded_db, rid, Planner(VACATION + CARE))
    first, = _open_cards(seeded_db, rid)
    said = db_client.post(f"{BASE}/cards/{first['id']}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=first["version"], instruction=INSTRUCTION))
    assert said.status_code == 200, said.text
    with seeded_db.begin() as conn:  # 원장 말로 오른 판은 사람이 초안을 고친 것이 아니에요
        cards.update_card(conn, ORG, first["id"], first["version"] + 1, {"draft": {"text": "[TEST] 다시 점검한 초안"}})
        assert cards.get_card(conn, ORG, first["id"])["draft"]["text"] == "[TEST] 다시 점검한 초안"
    seen = _spy(monkeypatch)
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": SHOES}).status_code == 201
    run_all(seeded_db, rid, Planner(SHOES))
    card, _ = _open_cards(seeded_db, rid)
    assert _detail(db_client, card["id"])["director_instruction"]["text"] == INSTRUCTION
    assert any("돌봄 되는지도요" in text_ for text_ in seen) and not any("행정실" in text_ for text_ in seen)


TRIP = f"{EVENT} 준비물이랑 출발 시각 알려 주세요"
THANKS = "[TEST] 네 감사합니다"


class Thanks(Planner):
    def json(self, system, user):
        data = super().json(system, user)
        return dict(data, intent="notice", items=[dict(item, intent="notice") for item in data["items"]])


def _write_part(data):
    """작성 AI 대역. 준비물만 자료에 있어 나머지는 '확인한 뒤 알려 드릴게요'(partial)로 남겨요."""
    source = next((c for c in data["chunks"] if QUOTE in c["content"]), None)
    if not source:
        return dict(text="", evidence=[], no_evidence=True)
    evidence = [dict(chunk_id=source["chunk_id"], quote=QUOTE)]
    return dict(text="", evidence=evidence, no_evidence=True, partial=True, conflict=False,
                facts=[dict(text="물통을 준비해 주세요.", evidence=evidence)], unanswered=["출발 시각"])


def _say(client, engine, rid, planner):
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                       json={"body": planner.quotes[0]}).status_code == 201
    run_all(engine, rid, planner)


def _send(client, card, body):
    sent = decide(client, card["id"], "edit_approve", card["version"], edited_content={"text": body})
    assert sent.status_code == 200, sent.text
    return sent.json()["request"]["status"]


@pytest.fixture
def promised(db_client, seeded_db, monkeypatch):
    """일부만 답하고 나머지를 알려 드리기로 한 초안을 그대로 보낸 문의예요."""
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, _write_part)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=TRIP, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    run_all(seeded_db, req["id"], Planner(TRIP))
    card, = _open_cards(seeded_db, req["id"])
    assert decide(db_client, card["id"], "approve", card["version"]).status_code == 200
    assert _turn(db_client, seed.TEACHER, card["id"])  # 이어 쓰기 전에는 '마무리하기'로 남아요
    return req["id"], card


def test_promise_moves_to_new_card_when_parent_writes_again(db_client, seeded_db, promised):
    """이어 쓰면 약속한 질문은 새 카드가 맡고, 처리 완료가 안 되는 옛 카드는 '선생님 차례'에서 빠져요."""
    rid, old = promised

    def shown(cid):
        card = _detail(db_client, cid)["card"]
        return card["passed_over"], card["next_card_id"]
    assert shown(old["id"]) == (False, None)
    _say(db_client, seeded_db, rid, Planner(SHOES))
    left, shoes = _open_cards(seeded_db, rid)
    # 옛 카드를 직접 열어도 물러난 카드인 것과 남은 질문을 맡은 새 카드를 알 수 있어요.
    assert shown(old["id"]) == (True, str(left["id"]))
    assert shown(left["id"]) == shown(shoes["id"]) == (False, None)
    assert (left["evidence_start"], left["evidence_end"]) == (old["evidence_start"], old["evidence_end"])
    assert "출발 시각" in _detail(db_client, left["id"])["card"]["draft"]["text"]
    assert _send(db_client, shoes, "[TEST] 실내화 챙겨 주세요.") == "awaiting_review"
    assert _turn(db_client, seed.TEACHER, left["id"])
    assert _send(db_client, left, "[TEST] 9시에 출발해요.") == "sent_or_booked"
    assert shown(old["id"]) == (True, str(left["id"]))  # 새 카드까지 답한 뒤에도 같아요
    assert not _turn(db_client, seed.TEACHER, old["id"]) and _turn(db_client, seed.TEACHER, old["id"], "done")

    _say(db_client, seeded_db, rid, Planner("[TEST] 도시락도 싸나요?"))
    assert len(_open_cards(seeded_db, rid)) == 1  # 답을 마친 약속은 다시 할 일이 되지 않아요


def test_promise_survives_thanks_and_messages_before_any_answer(db_client, seeded_db, promised):
    """고맙다는 말만 남겨도 약속은 남고, 답하기 전에 또 물어도 약속과 새 질문이 함께 남아요."""
    rid, old = promised
    _say(db_client, seeded_db, rid, Thanks(THANKS))
    left, = _open_cards(seeded_db, rid)
    assert (left["evidence_start"], left["evidence_end"]) == (old["evidence_start"], old["evidence_end"])
    _say(db_client, seeded_db, rid, Planner(SHOES))
    left, shoes = _open_cards(seeded_db, rid)
    assert (left["evidence_start"], left["evidence_end"]) == (old["evidence_start"], old["evidence_end"])

    # 새 카드의 초안도 일부만 답한 채 그대로 보내면, 그 카드는 최신 글을 맡고 있어 마무리할 수 있어요.
    _send(db_client, shoes, "[TEST] 실내화 챙겨 주세요.")
    assert decide(db_client, left["id"], "approve", left["version"]).json()["request"]["status"] == "sent_or_booked"
    assert _turn(db_client, seed.TEACHER, left["id"]) and not _turn(db_client, seed.TEACHER, old["id"])
    assert decide(db_client, left["id"], "complete", left["version"] + 1, reason_text="[TEST] 전화").status_code == 200


def _half_answered(client, engine):
    """방학은 답이 나갔고, 돌봄은 원장님 지시를 받은 채 아직 답하지 않은 글이에요."""
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=VACATION + CARE, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    rid = req["id"]
    run_all(engine, rid, Planner(VACATION, CARE.strip()))
    vacation, care = _open_cards(engine, rid)
    assert _send(client, vacation, "[TEST] 12/26부터 방학이에요.") == "awaiting_review"
    report = decide(client, care["id"], "escalate", care["version"]).json()["next_card_id"]
    assert client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                       json=dict(version=1, instruction=INSTRUCTION)).status_code == 200
    return rid, care


def _span(card):
    return card["evidence_start"], card["evidence_end"]


class Mixed(Planner):
    """고맙다는 말에 상담 부탁이 섞인 글. 여러 업무로 나누는 경로를 타요."""

    def json(self, system, user):
        data = super().json(system, user)
        thanks, meet = data["items"]
        return dict(data, intent="notice", items=[dict(thanks, intent="notice"), dict(meet, work_type="consultation")])


@pytest.mark.parametrize("planner", [Thanks(THANKS), Mixed(THANKS, "다음 주에 상담도 하고 싶어요")], ids=["single", "mixed"])
def test_unanswered_question_survives_thanks(db_client, seeded_db, monkeypatch, planner):
    """고맙다는 말만 하거나 상담을 함께 부탁해도, 답 안 한 질문과 원장 지시는 새 카드에 남아요."""
    model(monkeypatch, _write)
    rid, care = _half_answered(db_client, seeded_db)
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                          json={"body": " ".join(planner.quotes)}).status_code == 201
    run_all(seeded_db, rid, planner)
    carried, = _open_cards(seeded_db, rid)
    assert _span(carried) == _span(care)
    assert _detail(db_client, carried["id"])["director_instruction"]["text"] == INSTRUCTION


def test_unanswered_question_survives_two_messages_in_a_row(db_client, seeded_db, monkeypatch):
    """선생님이 답하기 전에 두 번 이어 써도 남은 질문·분류·지시가 남고, 답이 나간 질문은 다시 나오지 않아요."""
    model(monkeypatch, _write)
    rid, care = _half_answered(db_client, seeded_db)
    _say(db_client, seeded_db, rid, Planner(SHOES))
    _say(db_client, seeded_db, rid, Planner("[TEST] 도시락도 싸나요?"))
    carried, shoes, fresh = _open_cards(seeded_db, rid)
    assert _span(carried) == _span(care)
    assert _detail(db_client, carried["id"])["director_instruction"]["text"] == INSTRUCTION
    # 답이 나간 뒤에 온 두 글은 저마다 카드가 있어요. 이미 답한 방학 질문은 섞이지 않아요.
    with seeded_db.connect() as conn:
        said = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
    assert [said[slice(*_span(card))] for card in (shoes, fresh)] == [SHOES, "[TEST] 도시락도 싸나요?"]

    _send(db_client, shoes, "[TEST] 실내화 챙겨 주세요.")
    _send(db_client, fresh, "[TEST] 도시락도 챙겨 주세요.")
    _say(db_client, seeded_db, rid, Planner("[TEST] 버스는 몇 시예요?"))
    carried, bus = _open_cards(seeded_db, rid)
    assert _span(carried) == _span(care) and bus["evidence_start"] > fresh["evidence_end"]
    _send(db_client, carried, "[TEST] 돌봄은 행정실에 신청해 주세요.")
    _send(db_client, bus, "[TEST] 9시예요.")
    _say(db_client, seeded_db, rid, Planner("[TEST] 간식도 있나요?"))
    assert len(_open_cards(seeded_db, rid)) == 1  # 모두 답했으니 새 질문만 남아요


def test_carried_question_keeps_flags_when_report_is_recorded(db_client, seeded_db, monkeypatch):
    """사람 보고가 같은 배정에 나중에 기록돼도, 이어 받은 질문은 처음 정한 분류를 그대로 써요."""
    model(monkeypatch, _write)
    rid, care = _half_answered(db_client, seeded_db)
    with seeded_db.begin() as conn:
        first = conn.scalar(text("""SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
                                    AND detail->>'dispatch_id'=:key"""), dict(rid=rid, key=str(care["dispatch_id"])))
        conn.execute(text("""UPDATE events SET detail=jsonb_set(detail,'{flags,child_info}','"other"') WHERE request_id=:rid
                             AND action='assigned' AND detail->>'dispatch_id'=:key"""), dict(rid=rid, key=str(care["dispatch_id"])))
        record(conn, commands.get_request(conn, ORG, rid), "assigned", dispatch_id=str(care["dispatch_id"]))
    _say(db_client, seeded_db, rid, Planner(SHOES))
    carried = _open_cards(seeded_db, rid)[0]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
                                   AND detail->>'dispatch_id'=:key"""), dict(rid=rid, key=str(carried["dispatch_id"]))
                           ) == dict(first, child_info="other")


@pytest.mark.parametrize("start", ["promised", "half"])
@pytest.mark.parametrize("last", [Planner("[TEST] 도시락도 싸나요?"), Thanks(THANKS)], ids=["question", "thanks"])
def test_open_question_survives_a_message_sent_while_drafting(db_client, seeded_db, monkeypatch, request, start, last):
    """이어 쓴 글의 초안을 쓰는 사이 또 써서 그 판이 카드 없이 끝나도, 앞의 약속·답 안 한 질문은 새 카드로 이어져요."""
    if start == "promised":
        rid, old = request.getfixturevalue("promised")
    else:
        upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
        model(monkeypatch, _write)
        rid, old = _half_answered(db_client, seeded_db)
    write, sent = reply._Model.json, []

    def write_late(self, system, user):
        if not sent:
            sent.append(db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                                       json={"body": last.quotes[0]}).status_code)
        return write(self, system, user)
    monkeypatch.setattr(reply._Model, "json", write_late)
    _say(db_client, seeded_db, rid, Planner(SHOES))
    assert sent == [201] and not _open_cards(seeded_db, rid)
    run_all(seeded_db, rid, last)
    assert _span(_open_cards(seeded_db, rid)[0]) == _span(old)


@pytest.mark.parametrize("missing", ["{flags}", "{flags,child_info}"], ids=["no-record", "old-record"])
def test_carried_question_without_a_record_is_kept_from_ai(db_client, seeded_db, monkeypatch, missing):
    """AI가 민감하지 않다고 답한 기록이 없는 질문은 이어 받을 때도 민감한 것으로 보고, 답 쓰는 AI에 보내지 않아요."""
    upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid, care = _half_answered(db_client, seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("""UPDATE events SET detail=detail #- CAST(:missing AS text[]) WHERE request_id=:rid
                             AND action='assigned' AND detail->>'dispatch_id'=:key"""),
                     dict(missing=missing, rid=rid, key=str(care["dispatch_id"])))
    seen = _spy(monkeypatch)
    _say(db_client, seeded_db, rid, Planner(SHOES))
    carried, _ = _open_cards(seeded_db, rid)
    assert _span(carried) == _span(care) and seen and not any("돌봄 되는지도요" in text_ for text_ in seen)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""SELECT detail->'flags'->>'child_info' FROM events WHERE request_id=:rid
                                   AND action='assigned' AND detail->>'dispatch_id'=:key"""),
                           dict(rid=rid, key=str(carried["dispatch_id"]))) == "other"


@pytest.mark.parametrize("told", [False, True], ids=["plain", "instructed"])
def test_answer_after_instruction_is_not_saved_for_other_families(db_client, seeded_db, monkeypatch, told):
    """원장님 지시를 보고 쓴 답은 다른 가정 질문의 참고 답으로 저장하지 않아요. 지시가 없으면 전처럼 저장해요."""
    from app.modules.memories import saved_answers

    monkeypatch.setattr(saved_answers.embedding, "enabled", lambda: True)
    monkeypatch.setattr(saved_answers.embedding, "embed", lambda texts: [[1.0] + [0.0] * 1023 for _ in texts])
    upload(f"{EVENT} {QUOTE}")

    def write(data):
        source = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="[TEST] 물통을 챙겨 주세요.", no_evidence=False,
                    evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])
    model(monkeypatch, write)
    body = f"{EVENT} 준비물 알려 주세요"
    with seeded_db.begin() as conn:
        rid = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD, body=body,
                              client_request_id=str(uuid4()), trace_id="[TEST]", design="a")[0]["id"]
    run_all(seeded_db, rid, Planner(body))
    card, = _open_cards(seeded_db, rid)
    if told:
        report = decide(db_client, card["id"], "escalate", card["version"]).json()["next_card_id"]
        assert db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction=INSTRUCTION)).status_code == 200
        card, = _open_cards(seeded_db, rid)
    _send(db_client, card, "[TEST] 물통이랑 여벌 옷을 챙겨 주세요.")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM saved_answers")) == (0 if told else 1)


class Told(Planner):
    """항목마다 감독 AI의 판정을 따로 적어요."""

    def __init__(self, quotes, whole=None, **marks):
        super().__init__(*quotes)
        self.whole, self.marks = whole or {}, marks

    def json(self, system, user):
        data = super().json(system, user)
        last = data["items"].pop()
        return dict(data, items=[*data["items"], dict(last, **self.marks)], **self.whole)


def _asked(engine, body, planner):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD, body=body,
                                 client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    run_all(engine, req["id"], planner)
    return req["id"]


def _reports(engine, rid):
    with engine.connect() as conn:
        return conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid AND kind='director_report'"), dict(rid=rid))


FOLLOW_UPS = pytest.mark.parametrize("planner", [Planner(SHOES), Mixed(THANKS, "다음 주에 상담도 하고 싶어요")],
                                     ids=["single", "mixed"])


@FOLLOW_UPS
def test_question_marked_normal_can_be_answered_after_follow_up(db_client, seeded_db, monkeypatch, planner):
    """선생님이 '일반으로' 바꾼 질문은 이어 쓴 뒤에도 일반이에요. 옛 '판단 필요'가 되살아나 보내기를 막지 않아요."""
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, _write_part)
    unsure = dict(risk_level="uncertain")
    rid = _asked(seeded_db, TRIP, Told((TRIP,), unsure, **unsure))
    old, = _open_cards(seeded_db, rid)
    changed = db_client.post(f"{BASE}/cards/{old['id']}/reclassify", headers=auth(seed.TEACHER),
                             json=dict(version=old["version"], risk_level="normal", reason="[TEST] 일반 문의"))
    assert changed.status_code == 200, changed.text
    old, = _open_cards(seeded_db, rid)
    assert decide(db_client, old["id"], "approve", old["version"]).status_code == 200  # 나머지는 알려 드리기로 하고 보내요
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                          json={"body": " ".join(planner.quotes)}).status_code == 201
    run_all(seeded_db, rid, planner)
    carried = _open_cards(seeded_db, rid)[0]
    assert _span(carried) == _span(old)
    _send(db_client, carried, "[TEST] 9시에 출발해요.")


OTHERS = " 같은 반 친구 엄마 전화번호도 알려 주세요"


def _instructed(client, engine):
    """방학은 답이 나갔고, 권한 밖 질문은 원장님 지시를 받은 채 아직 답하지 않은 글이에요."""
    rid = _asked(engine, VACATION + OTHERS, Told((VACATION, OTHERS.strip()), out_of_scope_kind="others_privacy"))
    with engine.connect() as conn:
        report = conn.execute(text("SELECT id,version FROM cards WHERE request_id=:rid AND kind='director_report'"),
                              dict(rid=rid)).mappings().one()
    told = client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                       json=dict(version=report["version"], instruction=INSTRUCTION))
    assert told.status_code == 200, told.text
    vacation, others = _open_cards(engine, rid)
    assert _send(client, vacation, "[TEST] 12/26부터 방학이에요.") == "awaiting_review"
    return rid, others


@FOLLOW_UPS
def test_instructed_question_is_not_reported_again(db_client, seeded_db, monkeypatch, planner):
    """원장님이 지시한 권한 밖 질문은 다시 보고하지 않아요. AI 초안 없이, 지시가 보이는 직접 쓰는 카드로 이어져요."""
    upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid, others = _instructed(db_client, seeded_db)
    seen = _spy(monkeypatch)
    for step in (planner, Planner("[TEST] 도시락도 싸나요?")):  # 한 번 더 이어 써도 같아요
        assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                              json={"body": " ".join(step.quotes)}).status_code == 201
        run_all(seeded_db, rid, step)
        carried = _open_cards(seeded_db, rid)[0]
        detail = _detail(db_client, carried["id"])
        assert _span(carried) == _span(others) and _reports(seeded_db, rid) == 1
        assert detail["request"]["status"] == "awaiting_review"
        assert detail["director_instruction"]["text"] == INSTRUCTION
        assert not detail["card"]["draft"].get("text")
        assert "원장님이 확인한 질문" in detail["card"]["check_result"]["issues"][0]["problem"]
    assert seen and not any("친구 엄마 전화번호" in text_ for text_ in seen)
    _send(db_client, carried, "[TEST] 번호는 알려 드리기 어려워요.")


@pytest.mark.parametrize("off", [False, True], ids=["failed", "turned-off"])
def test_instructed_question_stays_when_the_reading_ai_stops(db_client, seeded_db, monkeypatch, off):
    """접수를 나누는 AI가 멈추거나 꺼져 있어도, 원장님이 지시한 질문은 다시 보고하지 않고 직접 쓰는 카드로 남아요."""
    upload(f"[TEST] 방학 중 돌봄 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid, others = _instructed(db_client, seeded_db)
    seen = _spy(monkeypatch)
    for body in (SHOES, "[TEST] 도시락도 싸나요?"):  # 한 번 더 이어 써도 같아요
        assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": body}).status_code == 201
        if off:
            monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
            with seeded_db.connect() as conn:
                key = next(row["id"] for row in dispatches(conn, rid) if row["seq"] is None and row["status"] == "open")
            entry.run_dispatch(key)
        else:
            run_all(seeded_db, rid, SimpleNamespace(json=Mock(side_effect=ModelError("[TEST] 멈춤"))))
        carried = _open_cards(seeded_db, rid)[0]
        detail = _detail(db_client, carried["id"])
        assert _span(carried) == _span(others) and _reports(seeded_db, rid) == 1
        assert detail["director_instruction"]["text"] == INSTRUCTION
        assert "원장님이 확인한 질문" in detail["card"]["check_result"]["issues"][0]["problem"]
    assert not any("친구 엄마 전화번호" in text_ for text_ in seen)
    _send(db_client, carried, "[TEST] 번호는 알려 드리기 어려워요.")


def test_carried_question_without_a_record_is_not_raised_by_words(db_client, seeded_db, monkeypatch):
    """분류 기록이 없는 옛 질문을 낱말만 보고 긴급으로 올리지 않아요. 위험은 대화 전체를 본 이번 판의 판정을 따라요."""
    model(monkeypatch, _write)
    leak = " 사진 유출 방지 규정도 알려 주세요"
    rid = _asked(seeded_db, VACATION + leak, Told((VACATION, leak.strip()), urgency="normal"))
    vacation, rule = _open_cards(seeded_db, rid)
    assert _send(db_client, vacation, "[TEST] 12/26부터 방학이에요.") == "awaiting_review"
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE events SET detail=detail-'flags' WHERE request_id=:rid AND action='assigned'"), dict(rid=rid))
    _say(db_client, seeded_db, rid, Planner(SHOES))
    carried, shoes = _open_cards(seeded_db, rid)
    assert _span(carried) == _span(rule) and not _reports(seeded_db, rid)
    assert _detail(db_client, carried["id"])["request"]["risk_level"] == "normal"


CANCEL = "[TEST] 아까 여쭤본 건 취소할게요. 답장 안 하셔도 돼요."


class Closing(Planner):
    """감독 AI 대역. 새 글을 나누면서, 거두거나 바꿨다고 읽은 앞 질문의 번호를 함께 적어요."""

    def __init__(self, *quotes, intent="notice", withdrawn=(), changed=(), **more):
        super().__init__(*quotes)
        self.intent, self.marks, self.more, self.shown = intent, dict(withdrawn=[*withdrawn], changed=[*changed]), more, None

    def json(self, system, user):
        self.shown = [(row["no"], row["quote"]) for row in json.loads(user).get("open_asks", ())]
        assert ("거두기만 한 글" in system) == bool(self.shown)  # 답을 기다리는 질문이 있을 때만 이 설명을 붙여요
        data = super().json(system, user)
        return dict(data, **self.marks, intent=self.intent, items=[dict(item, intent=self.intent) for item in data["items"]]) | self.more


def _question(engine, *parts):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body="".join(parts), client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    run_all(engine, req["id"], Planner(*(part.strip() for part in parts)))
    return req["id"]


def _reviews(client, rid):
    rows = client.get(f"{BASE}/staff/reviews?size=100", headers=auth(seed.TEACHER)).json()["items"]
    return [row for row in rows if row["target"]["source_id"] == str(rid)]


def _confirm(client, review):
    done = client.post(f"{BASE}/staff/reviews/{review['id']}/decisions", headers=auth(seed.TEACHER),
                       json=dict(version=review["version"], action="confirm"))
    assert done.status_code == 200, done.text


def _shown(client, rid):
    """보호자에게 보이는 상태와 말. 목록과 상세가 같아요."""
    row = next(r for r in client.get(f"{BASE}/requests?size=100", headers=auth(seed.PARENT)).json()["items"] if r["id"] == str(rid))
    detail = client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["request"]
    assert (row["status"], row["status_label"]) == (detail["status"], detail["status_label"])
    return row["status"], row["status_label"]


def _closed(engine, rid):
    with engine.connect() as conn:
        return conn.scalars(text("SELECT detail->>'ask_closed' FROM events WHERE request_id=:id AND detail ? 'ask_closed' ORDER BY id"),
                            dict(id=rid)).all()


def test_withdrawn_question_gets_no_new_draft(db_client, seeded_db, monkeypatch):
    """물은 것을 거두면 새 초안을 만들지 않고, 담임에게는 확인할 글로만 보여요. 그 뒤에 이어 써도 되살아나지 않아요."""
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION)
    assert len(_open_cards(seeded_db, rid)) == 1
    seen, planner = _spy(monkeypatch), Closing(CANCEL, withdrawn=[1])
    _say(db_client, seeded_db, rid, planner)
    assert planner.shown == [(1, VACATION)]
    assert not _open_cards(seeded_db, rid) and not seen and _closed(seeded_db, rid) == ["withdrawn"]
    review, = _reviews(db_client, rid)
    assert review["request_preview"] == CANCEL
    assert _shown(db_client, rid) == ("awaiting_review", "선생님 확인 중")
    _confirm(db_client, review)
    assert not _reviews(db_client, rid) and _shown(db_client, rid) == ("completed", "선생님이 확인했어요")


def test_withdrawn_question_does_not_come_back(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION)
    _say(db_client, seeded_db, rid, Closing(CANCEL, withdrawn=[1]))
    planner = Closing(SHOES, intent="ask")
    _say(db_client, seeded_db, rid, planner)
    shoes, = _open_cards(seeded_db, rid)
    assert planner.shown == [] and shoes["evidence_start"] > len(VACATION + CANCEL)


def test_only_the_withdrawn_question_closes(db_client, seeded_db, monkeypatch):
    """둘을 물었다가 하나만 거두면 나머지 질문은 그대로 새 카드가 맡아요."""
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION, CARE)
    _, care = _open_cards(seeded_db, rid)
    planner = Closing("[TEST] 방학 날짜는 찾았어요. 돌봄만 알려 주세요.", withdrawn=[1])
    _say(db_client, seeded_db, rid, planner)
    assert planner.shown == [(1, VACATION), (2, CARE.strip())]
    assert [_span(card) for card in _open_cards(seeded_db, rid)] == [_span(care)] and _closed(seeded_db, rid) == ["withdrawn"]


def test_withdrawing_the_rest_after_an_answer_is_shown_to_the_teacher(db_client, seeded_db, monkeypatch):
    """하나는 답을 받고 남은 하나를 거둬도, 담임은 왜 카드가 사라졌는지 확인할 글로 봐요."""
    model(monkeypatch, _write)
    rid, _ = _half_answered(db_client, seeded_db)
    _say(db_client, seeded_db, rid, Closing(CANCEL, withdrawn=[1]))
    assert not _open_cards(seeded_db, rid) and [row["request_preview"] for row in _reviews(db_client, rid)] == [CANCEL]


def test_promised_answer_can_be_withdrawn(db_client, seeded_db, promised):
    rid, _ = promised
    planner = Closing(CANCEL, withdrawn=[1])
    _say(db_client, seeded_db, rid, planner)
    assert planner.shown == [(1, TRIP)] and not _open_cards(seeded_db, rid) and _closed(seeded_db, rid) == ["withdrawn"]


def test_asking_again_differently_leaves_only_the_new_question(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid, again = _question(seeded_db, VACATION), "[TEST] 아, 방학 말고 개학이 언제인지요."
    _say(db_client, seeded_db, rid, Closing(again, intent="ask", changed=[1]))
    card, = _open_cards(seeded_db, rid)
    assert card["evidence_start"] > len(VACATION) and _closed(seeded_db, rid) == ["changed"]


@pytest.mark.parametrize("answer", [dict(), dict(withdrawn=[7]), dict(withdrawn="1"),
                                    dict(withdrawn=[1], urgency="urgent", risk_level="urgent", risk_category="child_safety")],
                         ids=["thanks", "unknown-number", "bad-shape", "urgent"])
def test_unclear_or_urgent_reading_keeps_the_question(db_client, seeded_db, monkeypatch, answer):
    """인사이거나 AI의 답 모양이 틀렸거나 급한 글이면 앞 질문을 닫지 않아요."""
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION)
    _say(db_client, seeded_db, rid, Closing(THANKS, **answer))
    assert not _closed(seeded_db, rid)
    if "urgency" not in answer:
        card, = _open_cards(seeded_db, rid)
        assert card["evidence_start"] == 0


@pytest.mark.parametrize("flags", [dict(risk_level="uncertain"), dict(urgency="urgent"), dict(by_hand="fee"), dict(fee_report=True),
                                   dict(out_of_scope_kind="payment"), {"risk_level": None}])
def test_questions_someone_must_judge_are_never_offered_for_closing(flags):
    row = dict(id="q", work_type="inquiry", evidence_start=0, evidence_end=len(VACATION), promised=False, unfinished=False,
               flags=dict(risk_level="normal", urgency="normal"))
    talk = [dict(id=1, body=VACATION), dict(id=2, body=CANCEL)]
    assert supervisor.waiting_questions(supervisor.Dialogue(talk, None, [row], 1), [row])
    row["flags"] = row["flags"] | flags
    assert not supervisor.waiting_questions(supervisor.Dialogue(talk, None, [row], 1), [row])


def test_thanks_after_the_answer_ends_when_the_teacher_confirms(db_client, seeded_db, monkeypatch):
    """답을 받은 뒤 고맙다고만 써도 담임이 확인할 글로 남고, 확인하면 끝나요. 전에는 아무에게도 안 보이고 '확인 중'에 멈췄어요."""
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION)
    card, = _open_cards(seeded_db, rid)
    assert _send(db_client, card, "[TEST] 12/26부터 방학이에요.") == "sent_or_booked"
    _say(db_client, seeded_db, rid, Thanks(THANKS))
    review, = _reviews(db_client, rid)
    assert review["request_preview"] == THANKS
    _confirm(db_client, review)
    assert _shown(db_client, rid) == ("completed", "선생님이 확인했어요")


def test_confirming_does_not_end_a_request_with_an_open_ask(db_client, seeded_db, monkeypatch):
    """함께 부탁한 상담을 담임이 아직 안 봤으면 끝내지 않아요. 그것까지 정하면 끝나요."""
    model(monkeypatch, _write)
    rid = _question(seeded_db, VACATION)
    card, = _open_cards(seeded_db, rid)
    assert _send(db_client, card, "[TEST] 12/26부터 방학이에요.") == "sent_or_booked"
    planner = Mixed(THANKS, "다음 주에 상담도 하고 싶어요")
    assert db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                          json={"body": " ".join(planner.quotes)}).status_code == 201
    run_all(seeded_db, rid, planner)
    meet, thanks = sorted(_reviews(db_client, rid), key=lambda row: "create_followup" not in row["allowed_actions"])
    assert thanks["request_preview"].startswith(THANKS)
    _confirm(db_client, thanks)
    assert _shown(db_client, rid)[0] == "awaiting_review"
    _confirm(db_client, next(row for row in _reviews(db_client, rid) if row["id"] == meet["id"]))
    assert _shown(db_client, rid)[0] == "completed"
