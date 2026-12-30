"""[TEST] 델타 기반 알레르기 추출·목록 합치기·옛 메모 보존·불일치 제거·재확인 탈락 단위 시험."""

from app.core.memory_rules import (
    allergy_snapshot,
    apply_allergy_delta,
    format_allergy_content,
    parent_candidates,
    project_allergy_candidate,
)


def test_delta_add_only_validates_against_parent_body_without_existing_allergies():
    """[TEST] AI는 기존 목록 없이 이번 말에서 더할 음식만 답하고, 코드가 원문 대조만 해요."""
    body = "[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요"
    raw = [dict(
        kind="care_note",
        content="달걀을 추가해 주세요.",
        structured=dict(category="알레르기", added=["달걀"]),
        replaces=99,  # AI가 replaces를 붙이더라도 알레르기는 무시해요
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["category"] == "알레르기"
    assert got[0]["structured"]["added"] == ["달걀"]
    assert "replaces" not in got[0]

    # 합치기는 코드가 지금 목록에 해요.
    merged, added, removed, unmatched = apply_allergy_delta(["우유", "땅콩"], added=got[0]["structured"]["added"])
    assert merged == ["우유", "땅콩", "달걀"]
    assert added == ["달걀"] and removed == [] and unmatched == []
    assert format_allergy_content(merged) == "우유, 땅콩, 달걀 알레르기가 있어요."


def test_delta_remove_requires_food_in_body_and_in_removed_quote():
    """[TEST] 검토 3번: 뺀다는 음식은 원문과 removed_quote에 글자 그대로 있어야 통과해요."""
    body = "[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요"
    # 엉뚱한 구절('달걀도 못 먹어요')로 '우유' 제거 시도 -> 차단 + 확인 안내
    bad_alerts = []
    bad = list(parent_candidates([dict(
        kind="care_note",
        content="우유 빼기",
        structured=dict(category="알레르기", removed=["우유"], removed_quote="달걀도 못 먹어요"),
    )], body, ["마루"], alerts=bad_alerts))
    assert bad == [] and bad_alerts and bad_alerts[0]["reason"] == "ambiguous"

    # 원문에 없는 음식('새우') 제거 시도 -> 차단
    ghost_alerts = []
    ghost = list(parent_candidates([dict(
        kind="care_note",
        content="새우 빼기",
        structured=dict(category="알레르기", removed=["새우"], removed_quote="달걀도 못 먹어요"),
    )], body, ["마루"], alerts=ghost_alerts))
    assert ghost == [] and ghost_alerts and ghost_alerts[0]["reason"] == "invalid_items"

    # 정상 제거: 원문과 removed_quote 모두에 음식 이름이 있음
    ok_body = "[TEST] 땅콩은 이제 괜찮대요"
    ok_alerts = []
    ok = list(parent_candidates([dict(
        kind="care_note",
        content="땅콩 빼기",
        structured=dict(category="알레르기", removed=["땅콩"], removed_quote="땅콩은 이제 괜찮대요"),
    )], ok_body, ["마루"], alerts=ok_alerts))
    assert not ok_alerts and len(ok) == 1
    assert ok[0]["structured"]["removed"] == ["땅콩"]
    merged, _, removed, unmatched = apply_allergy_delta(["우유", "땅콩"], removed=ok[0]["structured"]["removed"])
    assert merged == ["우유"] and removed == ["땅콩"] and unmatched == []


def test_delta_replace_keeps_unmentioned_items_and_blocks_contradiction():
    """[TEST] 바꾸기('우유 말고 달걀')는 언급 없는 땅콩을 손대지 않고, 같은 음식을 더하고 빼면 애매함으로 막아요."""
    body = "[TEST] 우유 말고 달걀 알레르기로 바꿔 주세요"
    raw = [dict(
        kind="care_note",
        content="달걀 알레르기가 있어요.",
        structured=dict(
            category="알레르기", added=["달걀"], removed=["우유"],
            removed_quote="우유 말고 달걀 알레르기로 바꿔 주세요",
        ),
    )]
    got, = parent_candidates(raw, body, ["마루"])
    merged, added, removed, unmatched = apply_allergy_delta(
        ["우유", "땅콩"], added=got["structured"]["added"], removed=got["structured"]["removed"],
    )
    assert merged == ["땅콩", "달걀"]
    assert added == ["달걀"] and removed == ["우유"] and unmatched == []

    # 같은 음식이 added와 removed 둘 다에 있으면 애매함으로 차단
    alerts = []
    clash = list(parent_candidates([dict(
        kind="care_note",
        content="우유 알레르기",
        structured=dict(
            category="알레르기", added=["우유"], removed=["우유"],
            removed_quote="우유 말고 달걀 알레르기로 바꿔 주세요",
        ),
    )], body, ["마루"], alerts=alerts))
    assert clash == [] and alerts and alerts[0]["reason"] == "ambiguous"


def test_delta_unmatched_remove_does_not_drop_anything():
    """[TEST] 달걀이 등록돼 있는데 '계란'을 뺀다고 하면 빼지 않고 unmatched로 돌려줘요."""
    merged, added, removed, unmatched = apply_allergy_delta(["우유", "달걀"], removed=["계란"])
    assert merged == ["우유", "달걀"]
    assert added == [] and removed == [] and unmatched == ["계란"]


def test_delta_clear_all_requires_verbatim_quote_and_rejects_mixed_add():
    """[TEST] 전체 해제는 원문 근거 구절이 있어야 통과하고, 더하기와 섞이면 애매함으로 막아요."""
    body = "[TEST] 이제 알레르기 다 나았대요"
    got, = parent_candidates([dict(
        kind="care_note",
        content="알레르기 해제",
        structured=dict(category="알레르기", clear_all=True, removed_quote="이제 알레르기 다 나았대요"),
    )], body, ["마루"])
    assert got["structured"]["clear_all"] is True
    assert got["structured"]["clear_allergy"] is True

    proj = project_allergy_candidate(got["content"], got["structured"], ["우유", "땅콩"])
    assert proj["clear_allergy"] is True
    assert proj["items"] == []
    assert proj["removed_items"] == ["우유", "땅콩"]
    assert "우유" in proj["content"] and "땅콩" in proj["content"]

    # 근거 구절 없으면 차단
    no_quote_alerts = []
    assert list(parent_candidates([dict(
        kind="care_note", content="해제",
        structured=dict(category="알레르기", clear_all=True, removed_quote="없는 말"),
    )], body, ["마루"], alerts=no_quote_alerts)) == []
    assert no_quote_alerts and no_quote_alerts[0]["reason"] == "ambiguous"


def test_delta_ambiguous_hallucinated_and_review_rejection_raise_alerts():
    """[TEST] 애매한 말·지어낸 음식·재확인 탈락(검토 13번) 모두 저장하지 않고 확인 안내를 남겨요."""
    amb_alerts = []
    assert list(parent_candidates([dict(
        kind="care_note", content="우유는 조금은 괜찮아요",
        structured=dict(category="알레르기", ambiguous=["우유"]),
    )], "[TEST] 우유는 조금은 괜찮아요", ["마루"], alerts=amb_alerts)) == []
    assert amb_alerts == [{"reason": "ambiguous", "ambiguous_items": ["우유"]}]

    hall_alerts = []
    assert list(parent_candidates([dict(
        kind="care_note", content="새우 알레르기가 있어요.",
        structured=dict(category="알레르기", added=["새우"]),
    )], "[TEST] 달걀도 못 먹어요", ["마루"], alerts=hall_alerts)) == []
    assert hall_alerts and hall_alerts[0]["reason"] == "invalid_items"

    # 검토 13번: 알레르기 후보가 안전 재확인(review)에서 떨어지면 무안내로 버리지 않고 확인 안내를 남겨요.
    rev_alerts = []
    assert list(parent_candidates([dict(
        kind="care_note", content="달걀 알레르기가 있어요.",
        structured=dict(category="알레르기", added=["달걀"]),
    )], "[TEST] 소아과 검사에서 달걀 알레르기가 나왔어요", ["마루"],
        review=lambda *_a: False, alerts=rev_alerts)) == []
    assert rev_alerts and rev_alerts[0]["reason"] == "ambiguous"


def test_allergy_snapshot_keeps_unknown_items_and_extra_text_legacy_notes_separate():
    """[TEST] 검토 1·9번: 품목 미정 행과 본문에만 음식이 더 적힌 옛 메모는 관리 대상에서 빼고 그대로 둬요."""
    canonical = dict(id=1, content="우유, 땅콩 알레르기가 있어요.", structured=dict(category="알레르기", items=["우유", "땅콩"]))
    unknown = dict(id=2, content="견과류는 호두까지 조심해 주세요.", structured=dict(category="알레르기", items=None))
    partial = dict(id=3, content="우유, 땅콩, 메밀 알레르기가 있어요.", structured=dict(category="알레르기", items=["우유", "땅콩"]))
    managed_items, managed_ids, legacy_rows, all_items = allergy_snapshot([canonical, unknown, partial])
    assert managed_items == ["우유", "땅콩"]
    assert managed_ids == [1]
    assert [r["id"] for r in legacy_rows] == [2, 3]
    assert all_items == ["우유", "땅콩"]


def test_non_allergy_candidate_cannot_replace_allergy_in_existing():
    """[TEST] 검토 8번: 일반 돌봄 후보가 알레르기 행을 replaces로 가리키면 replaces를 버려요."""
    body = "[TEST] 낮잠 전에 책을 읽어 주세요."
    existing = [dict(id=7, kind="care_note", content="우유 알레르기가 있어요.", structured=dict(category="알레르기"))]
    got, = parent_candidates([dict(kind="care_note", content=body, structured=dict(category="일반"), replaces=7)],
                             body, [], existing)
    assert "replaces" not in got
