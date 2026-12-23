"""[TEST] 확인된 문장별 대상(audience_lines)이 쓰기 AI·검사 AI가 받는 글에 들어가고, 근거 저장·응답에는 새지 않는다 (Y-430)."""

from agents import audience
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
    result = draft_answer("이불 언제 보내요", lambda kind, query: [chunk] if kind == "notice" else [], writer, checker,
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
