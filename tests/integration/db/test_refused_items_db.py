"""[TEST] 답해 줄 수 없는 부탁이 섞인 글: 그 부탁은 안내 한 번과 원장 보고로 끝나고 나머지 업무는 담임에게 그대로 남는다."""

import json

import pytest
from sqlalchemy import text

from agents.ask import OpenAIModel
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_reply import ORG, run_all, start
from tests.integration.db.test_fx_h7_refusal import response
from tests.integration.db.test_request_lock_timeout import cards_of
from tests.integration.db.test_second_consult import PLAIN, THANKS, asks, book, go_on, offered
from tests.fake_supervisor import preference_response

MEET, HEAD = "화요일 2시에 면담 부탁드려요.", "원감 선생님도 따로 뵙고 싶어요."
ITEM, HOUSE, LAST = "내일 준비물은 뭐예요?", "옆 동 사는 친구네 주소 좀요.", "하원은 몇 시예요?"
JOBS = {MEET: "consultation", HEAD: "consultation"}
REFUSED = {HEAD: "other_teacher", HOUSE: "others_privacy"}


class Reader:
    """감독 AI 대역. 받은 글에 있는 아는 문장을 순서대로 나눈다. changed는 AI가 원문과 다르게 옮겨 적은 인용이다."""

    def __init__(self, changed=None):
        self.changed = changed or {}

    def json(self, system, user):
        data = json.loads(user)
        if "text" in data:
            return preference_response(data, {MEET: dict(weekdays=[1], after="14:00", before="14:30")})
        body = data.get("open_text", data["body"])
        known = [q for q in (MEET, HEAD, ITEM, HOUSE, LAST, THANKS) if q in body]
        return dict(PLAIN, items=[dict(PLAIN, work_type=JOBS.get(q, "inquiry"), quote=self.changed.get(q, q), slot_quote=None,
                                       out_of_scope_kind=REFUSED.get(q), intent="notice" if q == THANKS else "ask")
                                  for q in sorted(known, key=body.index)])


@pytest.fixture
def written(monkeypatch):
    """감독 말고 답을 찾고 쓰고 검사하는 AI로 나간 글 전부."""
    calls = []

    def respond(self, system, user):
        calls.append(user)
        return dict(passed=True, issues=[]) if self.role == "CHECKER" else dict(calls=[], done=True) if self.role == "GATHER" else dict(
            text="", evidence=[], no_evidence=True)

    monkeypatch.setattr(OpenAIModel, "json", respond)
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    return calls


def ask(engine, kind, *quotes, changed=None):
    with engine.begin() as conn:
        rid = start(conn, kind, " ".join(quotes))
    run_all(engine, rid, Reader(changed))
    return rid


def add(engine, rid, body):
    with engine.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, body)
    run_all(engine, rid, Reader())


def notices(engine, rid):
    return [m["body"] for m in response(engine, rid) if m["sender_type"] == "agent"]


def kinds(engine, rid):
    return sorted(card["kind"] for card in cards_of(engine, rid) if card["status"] != "rejected")


def status(engine, rid):
    with engine.connect() as conn:
        return conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid))


def test_two_meetings_sent_as_a_question(seeded_db, db_client, written):
    rid = ask(seeded_db, "inquiry", MEET, HEAD)
    row, = asks(db_client)
    assert row["request_preview"] == MEET and status(seeded_db, rid) == "awaiting_review"
    assert notices(seeded_db, rid) == [OUT_OF_SCOPE_MESSAGES["other_teacher"]]
    assert kinds(seeded_db, rid) == ["director_report"]
    second = go_on(db_client, row)
    with seeded_db.connect() as conn:
        assert [m["body"] for m in commands.messages(conn, ORG, second)] == [MEET]


@pytest.mark.parametrize("kind, quotes", [("inquiry", (MEET, HEAD)), ("inquiry", (ITEM, HOUSE)), ("complaint", (ITEM, HOUSE)),
                                          ("consultation", (MEET, HEAD))])
def test_a_new_message_does_not_repeat_the_notice_or_the_report(seeded_db, written, kind, quotes):
    rid = ask(seeded_db, kind, *quotes)
    before = notices(seeded_db, rid), kinds(seeded_db, rid).count("director_report")
    add(seeded_db, rid, THANKS)
    assert (notices(seeded_db, rid), kinds(seeded_db, rid).count("director_report")) == before == (
        [OUT_OF_SCOPE_MESSAGES[REFUSED[quotes[1]]]], 1)
    assert not any(quotes[1] in call for call in written)


@pytest.mark.parametrize("more", [False, True], ids=["first", "after-thanks"])
def test_homeroom_meeting_is_still_booked(seeded_db, db_client, written, more):
    """상담으로 보낸 글에 다른 선생님과의 상담이 섞여도 담임 상담은 시간을 고르고 확정한다."""
    rid = ask(seeded_db, "consultation", MEET, HEAD)
    if more:
        add(seeded_db, rid, THANKS)
    assert notices(seeded_db, rid) == [OUT_OF_SCOPE_MESSAGES["other_teacher"]]
    assert offered(db_client, rid) and book(db_client, seeded_db, rid)


@pytest.mark.parametrize("quotes", [(ITEM, HOUSE), (ITEM, HOUSE, LAST)], ids=["after", "between"])
def test_complaint_reply_never_sees_the_refused_words(seeded_db, written, quotes):
    rid = ask(seeded_db, "complaint", *quotes)
    assert notices(seeded_db, rid) == [OUT_OF_SCOPE_MESSAGES["others_privacy"]]
    assert kinds(seeded_db, rid).count("director_report") == 1 and "reply_draft" in kinds(seeded_db, rid)
    assert written and not any(HOUSE in call for call in written)
    assert all(any(q in call for call in written) for q in quotes if q != HOUSE)
    assert status(seeded_db, rid) == "awaiting_review"


@pytest.mark.parametrize("kind, quotes", [("inquiry", (ITEM, HOUSE)), ("complaint", (ITEM, HOUSE)), ("consultation", (MEET, HEAD))])
def test_unplaced_refusal_is_handed_over_without_a_draft(seeded_db, written, kind, quotes):
    """AI가 적은 거절할 말을 원문에서 찾지 못하면 어느 AI도 답을 쓰지 않고 담임이 직접 답한다."""
    rid = ask(seeded_db, kind, *quotes, changed={HOUSE: "친구네 주소 부탁", HEAD: "원감 면담"})
    assert not written and not notices(seeded_db, rid)
    card, = [c for c in cards_of(seeded_db, rid) if c["kind"] != "director_report"]
    assert card["assignee_id"] == seed.TEACHER and not (card["draft"].get("text") or "").strip()
    assert [issue["problem"] for issue in card["check_result"]["issues"]] == [entry.BY_HAND["unplaced"]]


def test_text_with_only_refused_meeting_is_blocked_as_one(seeded_db, db_client, written):
    rid = ask(seeded_db, "inquiry", HEAD)
    assert notices(seeded_db, rid) == [OUT_OF_SCOPE_MESSAGES["other_teacher"]] and not asks(db_client) and not written
    assert kinds(seeded_db, rid) == ["director_report"] and status(seeded_db, rid) == "escalated"
