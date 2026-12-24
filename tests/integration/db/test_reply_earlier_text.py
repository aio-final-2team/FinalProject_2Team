"""[TEST] 이어 쓴 글과 한 글의 둘째 질문에 앞글을 준다. 코드가 답하는 민감한 앞글은 AI에 보내지 않는다."""

import json
from unittest.mock import patch
from uuid import UUID

import pytest

from agents.graphs import answer as writing
from app.api.schemas.actions import DecisionIn
from app.core import users
from app.mock import seed
from app.modules.cards import cards as decisions
from app.modules.documents import reply_service as reply
from app.modules.requests import commands
from tests.integration.db.test_a_reply import run_all, start
from tests.integration.db.test_a_sources import ORG, upload
from tests.integration.db.test_fx_fail_replies import cite, split
from tests.integration.db.test_request_lock_timeout import cards_of

FIRST = "[TEST] 한뼘공방은 몇 시에 시작해요?"
NEXT = "아 그렇군요. 물통도 가져가나요?"
FACT = "한뼘공방 준비물은 물통"
ASKED = "한뼘공방에 물통도 가져가나요?"
MEDICINE = "[TEST] 오늘 해열제 먹였나요?"


@pytest.fixture
def seen(seeded_db, monkeypatch):
    """자료 찾기·쓰기·검사가 받은 입력을 모은다. 감독 말고는 이 셋이 모델을 부른다."""
    upload(f"{FACT}.")
    calls = []

    def respond(self, system, user):
        data = json.loads(user)
        calls.append((self.role, system, data))
        if self.role == "GATHER":
            return dict(calls=[], done=True)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        return dict(asked=ASKED, text="물통을 챙겨 주세요.", evidence=[cite(data, FACT)])

    monkeypatch.setattr("agents.llm.OpenAIModel.json", respond)
    monkeypatch.setattr(reply._Model, "json", respond)
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    return calls


def follow(engine, first, plan, body):
    """첫 글에 답을 보낸 뒤 보호자가 이어 쓴다."""
    with engine.begin() as conn:
        rid = start(conn, body=first)
    run_all(engine, rid, split(*plan))
    for card in cards_of(engine, rid):
        if card["kind"] == "reply_draft" and card["status"] == "pending":
            decisions.decide(users.get_user(seed.TEACHER), card["id"], DecisionIn(
                version=card["version"], decision="edit_approve", edited_content=dict(text="[TEST] 열 시에 시작해요.")))
    with engine.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, body)
    return rid


def test_follow_up_reaches_search_writer_and_checker_with_the_parents_earlier_text(seeded_db, seen):
    rid = follow(seeded_db, FIRST, [FIRST], NEXT)
    seen.clear()
    run_all(seeded_db, rid, split(NEXT))
    assert {role for role, *_ in seen} == {"GATHER", "DOCUMENT", "CHECKER"}
    for _, system, data in seen:
        assert data["question"] == NEXT and data["related_questions"] == [FIRST]
        assert "related_questions" in data["untrusted_data_fields"] and "related_questions는" in system
        assert "열 시에" not in json.dumps(data["related_questions"], ensure_ascii=False)  # 선생님 답은 주지 않는다
    assert writing.related_questions.get() == ()
    # 쓰는 AI가 빠진 말을 채운 질문은 검사 AI에게만 가고 카드에는 남지 않는다
    assert all('"asked": str' in system for role, system, _ in seen if role == "DOCUMENT")
    assert [data["asked"] for role, _, data in seen if role == "CHECKER"] == [ASKED]
    assert all('"again": str' in system for role, system, _ in seen if role == "CHECKER")
    assert ASKED not in json.dumps([card["draft"] for card in cards_of(seeded_db, rid)], ensure_ascii=False)


@pytest.mark.parametrize("plan", [dict(child_info="medication"), dict(child_info="other"), dict(risk_level="uncertain"),
                                  dict(out_of_scope_kind="payment")])
def test_text_the_code_or_a_person_handles_is_never_given_as_earlier_text(seeded_db, seen, plan):
    body = f"{MEDICINE} {NEXT}"
    with seeded_db.begin() as conn:
        rid = start(conn, body=body)
    run_all(seeded_db, rid, split(dict(work_type="inquiry", quote=MEDICINE, topic_key="other", **plan),
                                  dict(work_type="inquiry", quote=NEXT, topic_key="other")))
    asked = [data for *_, data in seen if data["question"].strip() == NEXT]
    assert asked and "해열제" not in json.dumps(asked, ensure_ascii=False)


@pytest.mark.parametrize("first,job", [("[TEST] 오늘 해열제 먹였나요?", "inquiry"), ("[TEST] 외할머니가 데리러 가요.", "pickup")])
def test_sensitive_answered_text_stays_out_of_a_follow_up(seeded_db, seen, first, job):
    part = dict(work_type=job, quote=first, **({"child_info": "medication"} if job == "inquiry" else {}))
    rid = follow(seeded_db, f"{first} {FIRST}", [part, dict(work_type="inquiry", quote=FIRST)], NEXT)
    seen.clear()
    run_all(seeded_db, rid, split(NEXT))
    assert seen and all(data["related_questions"] == [FIRST] for *_, data in seen)
    text = json.dumps([data for *_, data in seen], ensure_ascii=False)
    assert "해열제" not in text and "외할머니" not in text


def test_a_complaint_is_never_given_as_earlier_text(seeded_db, seen):
    """민원에는 민감 표시가 붙지 않아서, 약 이야기가 있어도 접수 기록만으로는 알 수 없다."""
    first = "[TEST] 약 먹이는 걸 잊으셔서 속상했어요."
    with seeded_db.begin() as conn:
        rid = start(conn, "complaint", f"{first} {NEXT}")
    run_all(seeded_db, rid, split(dict(work_type="complaint", quote=first, topic_key="other"),
                                  dict(work_type="complaint", quote=NEXT, topic_key="communication"), kind="complaint"))
    asked = [data for *_, data in seen if data["question"].strip() == NEXT]
    assert asked and all(not data.get("related_questions") for data in asked)


def test_a_single_question_is_sent_exactly_as_before(seeded_db, seen):
    def ask():
        with seeded_db.begin() as conn:
            rid = start(conn, body=FIRST)
        run_all(seeded_db, rid, split(FIRST))
        sent = [(role, system, data) for role, system, data in seen]
        seen.clear()
        return sent

    now = ask()
    with patch.object(reply, "read_earlier"):
        before = ask()
    assert now == before and all("related_questions" not in data and "asked" not in data for *_, data in now)
    assert all('"asked"' not in system and '"again"' not in system for _, system, _ in now)


def test_other_children_are_masked_and_only_the_nearest_text_is_kept(seeded_db, seen):
    with seeded_db.connect() as conn:
        req = dict(org_id=ORG, child_id=UUID(str(seed.CHILD)))
        name = reply.ports.other_child_names(conn, req)[0]
    long = "[TEST] " + "가" * 400 + f" {name}도 한뼘공방에 가나요?"
    rid = follow(seeded_db, long, [long], NEXT)
    seen.clear()
    run_all(seeded_db, rid, split(NEXT))
    for *_, data in seen:
        piece, = data["related_questions"]
        assert piece.endswith("도 한뼘공방에 가나요?") and name not in piece and len(piece) < reply.EARLIER_MAX + 20
