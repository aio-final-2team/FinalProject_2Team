"""[TEST] 기존 검색 점수로 오래된 관련 기억을 앞에 두고 동점은 최신순을 지켜요."""
import pytest

from app.core.memory_selection import related_first


@pytest.mark.parametrize("query, first", [("물통을 정리했어요.", [7, 1, 2]), ("", [1, 2, 3]), ("  ", [1, 2, 3]), ("우산", [1, 2, 3])])
def test_related_memory_comes_first_and_ties_keep_recency(query, first):
    rows = [(f"가방 보관 위치 {i}", i) for i in range(1, 7)] + [("물통 보관 위치를 확인해 주세요.", 7)]
    ordered = [number for _, number in related_first(iter(rows), query, content=lambda row: row[0])]
    assert ordered[:3] == first and len(ordered) == 7
