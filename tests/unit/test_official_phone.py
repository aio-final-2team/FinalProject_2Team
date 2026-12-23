"""[TEST] 인용한 공식 자료에 글자 그대로 있는 전화번호만 민감정보로 보지 않는다."""

import pytest

from agents.graphs.answer import exposes, kept_text, masked_candidates

OFFICE = dict(chunk_id=1, source="notice", content="문의 031-123-4567, 010-2222-3333 / 계좌 123-45-678901 / 900101-1234567")
RECORD = dict(chunk_id=None, source="daily_record", record_id="r", record_date="2026-12-22", content="엄마 010-2222-3333")
CITED = [dict(chunk_id=1, quote="문의")]


@pytest.mark.parametrize("text,evidence,expected", [
    ("031-123-4567로 문의해 주세요.", CITED, False), ("010-2222-3333", CITED, False),
    ("010-2222-3333", [], True),  # 그 자료를 인용하지 않았다
    ("010-2222-3333", [dict(chunk_id=None, source="daily_record", record_id="r", quote="엄마")], True),
    ("031-123-9999", CITED, True), ("031-123-4567, 010-7777-8888", CITED, True),
    ("123-45-678901", CITED, True), ("900101-1234567", CITED, True),
])
def test_only_cited_office_phones_pass(text, evidence, expected):
    draft = dict(text=text, evidence=evidence)
    assert exposes(draft, [OFFICE, RECORD]) is expected
    assert bool(kept_text(draft, (), [OFFICE, RECORD])) is (bool(evidence) and not expected)


def test_everything_but_office_phones_is_masked():
    office, record = masked_candidates([OFFICE, RECORD])
    assert office["content"] == "문의 031-123-4567, 010-2222-3333 / 계좌 [계좌번호] / [주민등록번호]"
    assert record["content"] == "엄마 [전화번호]"
