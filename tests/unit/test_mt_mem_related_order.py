"""[TEST] 기존 검색 점수로 오래된 관련 기억을 고르고 동점은 최신순을 지켜요."""
import pytest

from app.core.memory_rules import prioritized_child_notes


def test_related_general_note_precedes_recent_notes_with_same_budget():
    rows = [("care_note", f"가방 보관 위치 {i}", None, i) for i in range(1, 7)]
    rows.append(("care_note", "물통 보관 위치를 확인해 주세요.", None, 7))
    selected = prioritized_child_notes(iter(rows), include_ids=True, query="물통을 정리했어요.", prompt_limits=True)
    assert [r["id"] for r in selected] == [7, 1, 2, 3, 4]
    assert prioritized_child_notes(rows) == [dict(kind=r[0], content=r[1]) for r in rows[:5]]


@pytest.mark.parametrize("query", ["", "  ", "주세요?", "우산"])
def test_no_match_and_equal_scores_preserve_recency_and_every_safety_note(query):
    rows = [("care_note", f"물통 메모 {i}", None, i) for i in range(1, 9)]
    rows += [("care_note", f"돌봄 {i}", "건강", i) for i in range(9, 13)]
    selected = prioritized_child_notes(rows, include_ids=True, query=query, prompt_limits=True)
    assert [r["id"] for r in selected] == [9, 10, 11, 12, 1, 2, 3, 4, 5]
    assert len(prioritized_child_notes(rows)) == 9  # legacy도 분류 메모를 전부 넣어요.


def test_related_categorized_note_comes_first_without_dropping_others():
    rows = [("care_note", "확인해 주세요.", "건강", i) for i in range(1, 4)]
    rows += [("care_note", "손수건을 확인해 주세요.", "건강", 4)]
    selected = prioritized_child_notes(rows, include_ids=True, query="손수건 정리", prompt_limits=True)
    assert [r["id"] for r in selected] == [4, 1, 2, 3]
    assert all(r["category"] == "건강" for r in selected)
