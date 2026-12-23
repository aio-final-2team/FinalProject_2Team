"""[TEST] 고른 자료 종류에 답이 없으면, 쓰는 AI가 못 답한다고 할 때만 질문 글로 모든 종류를 한 번 더 찾는다."""

from unittest.mock import Mock

import pytest

from app.mock import seed
from app.modules.daily_notes import ports as notes
from app.modules.documents import reply_service
from app.modules.documents.tools import CHILD_TOOLS
from tests.integration.db.test_a_sources import TODAY, upload
from tests.integration.db.test_fx_empty_read_gather import QUESTION, REST, ask
from tests.integration.db.test_fx_fail_care_inquiry import lookup, stored
from tests.integration.db.test_pr2fix_d import add_record

DECOY = "보라장화는 금요일에 가져가요"  # 자료 찾는 AI는 policy에서 이것만 찾는다


@pytest.fixture
def again(monkeypatch):
    monkeypatch.setattr(reply_service, "documents", search := Mock(wraps=reply_service.documents))
    return search


def test_answer_in_another_kind_is_found_without_other_classes(seeded_db, monkeypatch, again):
    upload(DECOY, kind="policy")
    upload(REST, kind="schedule")
    upload(f"점심 뒤 다른 반 {REST}", [seed.CLASS_SUN], kind="schedule")
    rid, result, seen = ask(seeded_db, monkeypatch, QUESTION, [REST], "보라장화")
    assert not result.holds and [role for role, _ in seen] == ["GATHER", "DOCUMENT", "DOCUMENT", "CHECKER"]
    first, second = seen[1][1]["chunks"], seen[2][1]["chunks"]
    assert second[:len(first)] == first and "다른 반" not in str(seen) and REST not in str(first)
    with seeded_db.connect() as conn:
        assert REST in stored(conn, rid)["draft"]["text"]


def test_answered_question_never_searches_again(seeded_db, monkeypatch, again):
    upload(REST, kind="policy")
    upload(f"점심 {DECOY}", kind="notice")
    _, _, seen = ask(seeded_db, monkeypatch, QUESTION, [REST], "조용히 쉬는 시간")
    assert [role for role, _ in seen] == ["GATHER", "DOCUMENT", "CHECKER"] and not again.called


@pytest.mark.parametrize("question,error", [("보라장화?", None), (QUESTION, RuntimeError("[TEST] 검색 오류"))])
def test_nothing_new_or_a_failed_search_ends_with_the_first_reply(seeded_db, monkeypatch, again, question, error):
    upload(DECOY, kind="policy")
    upload(REST, kind="schedule")
    again.side_effect = error
    _, result, seen = ask(seeded_db, monkeypatch, question, [REST], "보라장화")
    assert again.called and [role for role, _ in seen] == ["GATHER", "DOCUMENT"]
    assert [hold.code for hold in result.holds] == ["H3"]


def test_a_record_that_cannot_answer_brings_the_school_notice(seeded_db, monkeypatch):
    """접수 AI가 아이 기록만 고르면 안내문은 안 찾아져 있다. 쓰는 AI가 기록으로 못 답할 때 안내문을 찾는다."""
    upload(REST, kind="policy")
    upload(f"점심 뒤 다른 반 {REST}", [seed.CLASS_SUN], kind="policy")
    with seeded_db.begin() as conn:
        record = add_record(conn, TODAY)
    reads = {name: Mock(wraps=getattr(notes, name)) for name in CHILD_TOOLS}
    for name, read in reads.items():
        monkeypatch.setattr(notes, name, read)
    rid, result, seen = ask(seeded_db, monkeypatch, QUESTION, [REST], "안 씀",
                            lookup(QUESTION, "child_records", date=str(TODAY)))
    assert not result.holds and [role for role, _ in seen] == ["DOCUMENT", "DOCUMENT", "CHECKER"]
    first, second = seen[0][1]["chunks"], seen[1][1]["chunks"]
    assert [c["record_id"] for c in first] == [str(record)] and second[:1] == first and "다른 반" not in str(second)
    assert {c.args[-1] for c in reads["child_records"].call_args_list} == {TODAY}  # 다른 날 기록은 새로 열지 않는다
    assert not reads["daily_notes"].called and not reads["care"].called
    with seeded_db.connect() as conn:
        assert REST in stored(conn, rid)["draft"]["text"]
