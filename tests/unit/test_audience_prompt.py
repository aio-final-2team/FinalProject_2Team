"""[TEST] 확인된 문장별 대상(audience_lines)이 쓰기 AI·검사 AI가 받는 글에 들어가고, 근거 저장·응답에는 새지 않는다 (Y-430)."""

from pathlib import Path

from agents import audience
from agents.ask import NO_PERSON, Door
from agents.graphs import answer
from agents.graphs.answer import _verified_evidence, draft_answer
from tests.unit.test_answer_graph import Checker, Writer

QUILT = "낮잠 이불은 2주에 한 번 금요일에 보내 주세요."
FACT = f"'{QUILT}' → 이 안내의 대상: 만 3세 반. 이 아이(별빛반, 만 4세)는 해당 안 돼요."
LINES = [{"text": QUILT, "target": "만 3세 반", "applies": False, "fact": FACT}]
CHUNK = {"chunk_id": 7, "content": f"낮잠은 만 3세 새싹반만 잡니다.\n{QUILT}", "score": 0.9, "document_title": "낮잠 안내",
         "location": "낮잠", "effective_from": "2026-12-01", "audience_lines": LINES}


def run(chunk):
    writer = Writer({"text": "별빛반은 해당 안 돼요.", "evidence": [{"chunk_id": 7, "quote": QUILT}],
                     "no_evidence": False, "conflict": False})
    checker = Checker()
    result = draft_answer("이불 언제 보내요", lambda kind, query: [chunk] if kind == "notice" else [],
                          Door("답 쓰기", NO_PERSON, model=writer), Door("답 검사", NO_PERSON, model=checker),
                          who={"role": "학부모", "child": "하늘", "classroom": "별빛반", "age_group": 4})
    return result, writer, checker


def test_writer_and_checker_both_receive_the_audience_fact():
    result, writer, checker = run(CHUNK)
    assert writer.payloads[0]["chunks"][0]["audience_lines"] == LINES
    assert checker.payloads[0]["chunks"][0]["audience_lines"] == LINES
    assert FACT in writer.payloads[0]["chunks"][0]["audience_lines"][0]["fact"]
    assert result["evidence"][0]["chunk_id"] == 7


def test_answer_and_evidence_do_not_carry_the_audience_lines():
    result, _, _ = run(CHUNK)
    assert "audience_lines" not in str(result["evidence"]) and "audience_lines" not in str(result["text"])
    evidence, valid = _verified_evidence([{"chunk_id": 7, "quote": QUILT}], {("document", "7"): CHUNK})
    assert valid and set(evidence[0]) == {"chunk_id", "quote", "score"}


def test_unconfirmed_chunk_has_no_audience_key_so_nothing_changes():
    plain = {k: v for k, v in CHUNK.items() if k != "audience_lines"}
    _, writer, checker = run(plain)
    assert "audience_lines" not in writer.payloads[0]["chunks"][0] and "audience_lines" not in checker.payloads[0]["chunks"][0]


def test_only_whole_sentences_are_accepted_as_targets():
    content = "낮잠은 만 3세 새싹반만 잡니다. 만 4세 별빛반은 쉽니다.\n- 낮잠 이불은 2주에 한 번 보내요.\n| 3세 | 숲 체험 |\n"
    assert audience.is_sentence("낮잠은 만 3세 새싹반만 잡니다.", content)
    assert audience.is_sentence("만 4세 별빛반은 쉽니다.", content)
    assert audience.is_sentence("낮잠 이불은 2주에 한 번 보내요.", content)           # 목록 표시는 뺀다
    assert audience.is_sentence("| 3세 | 숲 체험 |", content)                         # 표는 한 줄이 문장 하나
    assert not audience.is_sentence("낮잠은 만 3세 새싹반만 잡니다. 만 4세 별빛반은 쉽니다.", content)  # 문장 둘을 묶으면 안 된다
    assert not audience.is_sentence("3세", content) and not audience.is_sentence("이불은 2주에", content)
    assert not audience.is_sentence("", content)


def test_the_reading_rule_is_attached_only_when_a_chunk_has_audience_lines(monkeypatch):
    rule = answer._prompt("audience_lines.md", "## 안내 대상").rstrip()
    plain = {k: v for k, v in CHUNK.items() if k != "audience_lines"}
    _, w_plain, c_plain = run(plain)
    _, w_with, c_with = run(CHUNK)
    for without, with_rule in ((w_plain.system, w_with.system), (c_plain.system, c_with.system)):
        assert "audience_lines" not in without and rule not in without
        assert with_rule.replace("\n" + rule + "\n", "", 1) == without  # 붙는 것은 이 규칙 하나뿐이다
    assert "audience_lines" not in Path(answer.PROMPTS, "situation.md").read_text(encoding="utf-8")  # 상황 카드 규칙 본문은 그대로
    monkeypatch.setattr(answer, "_audience_rule", lambda candidates: "")
    _, w_old, c_old = run(plain)
    assert (w_old.system, c_old.system) == (w_plain.system, c_plain.system)  # 확인된 문장이 없으면 지시문이 한 글자도 안 바뀐다


def test_the_rule_for_disagreeing_lines_is_attached_to_writer_and_checker_only_with_open_lines():
    rule = answer._prompt("open_lines.md", "## 다르게 적힌 줄").rstrip()
    plain = {k: v for k, v in CHUNK.items() if k != "audience_lines"}
    lines = [{"text": QUILT, "value": "금요일", "state": "원에 확인 중"}]
    (_, w_plain, c_plain), (result, w_open, c_open), (_, w_both, _) = (
        run(chunk) for chunk in (plain, plain | {"open_lines": lines}, CHUNK | {"open_lines": lines}))
    for without, with_rule in ((w_plain, w_open), (c_plain, c_open)):
        assert "open_lines" not in without.system and with_rule.system.replace("\n" + rule + "\n", "", 1) == without.system
        assert with_rule.payloads[0]["chunks"][0]["open_lines"] == lines
    assert rule in w_both.system and answer._prompt("audience_lines.md", "## 안내 대상").rstrip() in w_both.system
    assert "open_lines" not in str(result["evidence"])


def test_the_rule_for_calendar_facts_is_attached_to_writer_and_checker_only_with_day_lines():
    """설명이 없으면 AI가 사실 줄을 원문처럼 인용해 버려지고, 원장이 확인한 쉬는 날의 답이 빈칸이 된다."""
    rule = answer._prompt("day_lines.md", "## 원 일정과 식단").rstrip()
    plain = {k: v for k, v in CHUNK.items() if k != "audience_lines"}
    facts = ["개천절: 2025-10-03(금) 원이 쉬는 날. 원이 확인했다"]
    (_, w_plain, c_plain), (_, w_day, c_day) = (run(chunk) for chunk in (plain, plain | {"day_lines": facts}))
    for without, with_rule in ((w_plain, w_day), (c_plain, c_day)):
        assert "day_lines" not in without.system and with_rule.system.replace("\n" + rule + "\n", "", 1) == without.system
        assert with_rule.payloads[0]["chunks"][0]["원 일정과 식단"] == facts


def test_a_line_the_school_is_choosing_is_not_left_as_a_blank_conflict_card():
    lines = [{"text": QUILT, "value": "금요일", "state": "원에 확인 중"}]
    evidence = [{"chunk_id": 7, "quote": QUILT}]
    clash = {"text": "금요일과 목요일로 달라요.", "evidence": evidence, "no_evidence": False, "conflict": True}
    good = {"text": "요일은 원에서 확인하고 있어요.", "evidence": evidence, "no_evidence": False, "conflict": False}
    for chunk, replies, calls, shown in ((CHUNK | {"open_lines": lines}, (clash, good), 2, good["text"]),
                                         (CHUNK | {"open_lines": lines}, (clash, clash), 2, ""),  # 다른 충돌이 또 있으면 예전처럼 비운다
                                         (CHUNK, (clash, good), 1, "")):
        writer, left = Writer(None), list(replies)
        writer.json = lambda system, user, ask=writer.json: ask(system, user) or left.pop(0)
        result = answer.write_answer("이불 언제 보내요", [chunk], writer, Checker(), reply_card=True)
        assert (writer.calls, answer.card_text(result)) == (calls, shown)


def test_the_line_the_school_chose_is_cited_from_the_document_it_is_written_in():
    """[TEST] 실제 AI가 쓴 답 그대로다. 검색에는 맞지 않는 자료(1)만 나왔고, 맞는 줄은 자료 11에 있다."""
    lost, now = "학부모 상담 주간: 12월 7일~11일", "이번 학기 상담 주간은 12/14~12/18이에요. 문의 010-1234-5678"
    text = "이번 학기 학부모 상담 주간은 12월 14일~18일이에요."
    line = {"text": lost, "value": "12월 7일~11일", "state": "바뀜", "now": now, "now_chunk_id": 11}
    chosen, hidden = line, {k: v for k, v in line.items() if not k.startswith("now")}
    waiting = hidden | {"state": "원에 확인 중"}

    def written(cited, quote, **more):
        evidence = [{"chunk_id": cited, "quote": quote}]
        return {"text": text, "evidence": evidence, "facts": [{"text": text, "evidence": evidence}], "no_evidence": False,
                "conflict": False, "partial": False, "unanswered": []} | more

    partial = dict(partial=True, no_evidence=True, unanswered=["간식"])
    for open_line, reply, source in (
            (chosen, written(1, now), 11), (chosen, written(11, now), 11), (chosen, written(1, lost), 1),
            (chosen, written(1, now, **partial), 11),
            (chosen, written(12, now), None), (chosen, written(1, "상담 주간은 12월 14일부터예요."), None),  # 다른 자료, 고쳐 쓴 글
            (hidden, written(1, now), None), (waiting, written(1, now), None)):  # 보호자가 못 보는 자료, 고르기 전
        chunk = {"chunk_id": 1, "content": lost, "score": 1.0, "document_title": "12월 가정통신문", "open_lines": [open_line]}
        result = answer.write_answer("상담 주간 언제예요", [chunk], Writer(reply), Checker(), reply_card=True)
        assert [e["chunk_id"] for e in result["evidence"]] == ([source] if source else [])
        assert answer.card_text(result).startswith(text if source else "") and bool(answer.card_text(result)) == bool(source)
    chunk, called = chunk | {"open_lines": [chosen]}, text + " 문의 010-1234-5678"  # 인용한 줄에 적힌 원의 번호는 민감정보가 아니다
    assert [answer.exposes({"text": called, "evidence": [{"chunk_id": n}]}, [chunk]) for n in (11, 1)] == [False, True]


def test_the_rule_reaches_the_writer_when_only_the_second_search_brings_the_lines():
    plain = {k: v for k, v in CHUNK.items() if k != "audience_lines"} | {"chunk_id": 6}
    writer = Writer({"text": "확인할게요.", "evidence": [], "no_evidence": True, "conflict": False})
    answer.write_answer("이불 언제 보내요", [plain], writer, Checker(), reply_card=True, more=lambda: [CHUNK])
    rule = answer._prompt("audience_lines.md", "## 안내 대상").rstrip()
    assert writer.calls == 2 and rule in writer.system and writer.payloads[1]["chunks"][1]["audience_lines"] == LINES
