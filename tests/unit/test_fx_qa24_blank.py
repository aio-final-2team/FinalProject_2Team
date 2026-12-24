"""[TEST] 빈 준비물은 다음 등원 행사 본문만 쓰고 문서 제목·지난 일정을 버려요."""
from datetime import date

import pytest

from app.modules.daily_notes import review


@pytest.mark.parametrize("body,expected", [
    ("## 1쪽 11월 주요 일정\n11/16(월) 상담 주간 — 상담 기록\n"
     "## 2쪽 행사 준비\n11/27(금) 공방 — 개인 물통\n"
     "## 3쪽 지난 일정\n11/20(금) 상담 마감 — 상담 신청서", "11/27(금) 공방 — 개인 물통"),
    ("## 준비 안내\n11/27(금) 공방\n개인 물통\n\n## 지난 행사\n11/20(금) 상담", "11/27(금) 공방\n개인 물통"),
    ("## 11월 일정\n11/20(금) 상담", ""),
    ("## 11/27(금) 문서 제목\n날짜 없는 문서 원문", ""),
])
def test_blank_uses_next_attendance_facts(monkeypatch, body, expected):
    rows = [dict(source="notice", document_id="notice", document_title="[TEST] 통신문", chunk_id=1, content=body)]
    monkeypatch.setattr(review.documents, "note_materials", lambda *_args, **_kwargs: rows)
    monkeypatch.setattr(review.documents, "closed_spans", lambda *_args: [])
    class Scope:
        org_id = "org"
    lines, hold = review.supplies_lines(None, Scope(), date(2026, 11, 26), "")
    assert hold is None
    assert "\n".join(line["value"] for line in lines) == expected
    assert "#" not in str(lines)


def test_blank_drops_bold_marks_but_checks_dates_on_original_line(monkeypatch):
    body = "## 준비 안내\n**11/27(금) 공방** — __개인 물통__과 **이름 쓴 수건**을 보내 주세요."
    rows = [dict(source="notice", document_id="notice", document_title="[TEST] 통신문", chunk_id=1, content=body)]
    monkeypatch.setattr(review.documents, "note_materials", lambda *_args, **_kwargs: rows)
    monkeypatch.setattr(review.documents, "closed_spans", lambda *_args: [])

    class Scope:
        org_id = "org"
    lines, hold = review.supplies_lines(None, Scope(), date(2026, 11, 26), "")
    assert hold is None
    assert [line["value"] for line in lines] == ["11/27(금) 공방 — 개인 물통과 이름 쓴 수건을 보내 주세요."]
    assert "*" not in str(lines) and "__" not in str(lines)
