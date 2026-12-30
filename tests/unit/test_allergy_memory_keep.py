"""[TEST] 알레르기 기억 추가·제거·교체·전체 해제·조용한 누락 차단·애매한 말·AI 실패 단위 시험."""

from app.core.memory_rules import parent_candidates

EXISTING = [dict(
    id=1, kind="care_note", content="우유와 땅콩을 피해주세요.",
    structured=dict(category="알레르기", items=["우유", "땅콩"]),
)]


def test_add_allergy_merges_existing_and_new_item():
    """[TEST] 하나 더하기: 기존 우유·땅콩에 달걀을 더하면 셋이 모두 content와 items에 남아요."""
    body = "[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요"
    raw = [dict(
        kind="care_note",
        content="우유, 땅콩, 달걀 알레르기가 있어요.",
        structured=dict(category="알레르기", items=["우유", "땅콩", "달걀"], removed=[]),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["items"] == ["우유", "땅콩", "달걀"]
    assert all(food in got[0]["content"] for food in ("우유", "땅콩", "달걀"))
    assert "알레르기" in got[0]["content"]
    assert got[0]["replaces"] == 1


def test_add_allergy_without_repeating_existing_keeps_all_items():
    """[TEST] 하나 더하기(기존 항목 미언급): 새 글에 달걀만 써도 기존 우유·땅콩과 합쳐져요."""
    body = "[TEST] 달걀도 못 먹어요"
    raw = [dict(
        kind="care_note",
        content="우유, 땅콩, 달걀 알레르기가 있어요.",
        structured=dict(category="알레르기", items=["우유", "땅콩", "달걀"]),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["items"] == ["우유", "땅콩", "달걀"]
    assert all(food in got[0]["content"] for food in ("우유", "땅콩", "달걀"))


def test_silent_drop_blocks_save_and_raises_parent_check_alert():
    """[TEST] 조용한 누락 차단: AI가 기존 우유·땅콩을 말없이 빼고 달걀만 내면 저장하지 않고 확인 알림을 남겨요."""
    body = "[TEST] 마루 알레르기 정보에 달걀을 추가해 주세요. 우유와 땅콩은 그대로 유지할게요."
    for replaces in (1, None):
        raw = [dict(
            kind="care_note",
            content="달걀을 추가해 주세요.",
            structured=dict(category="알레르기", items=["달걀"]),
            replaces=replaces,
        )]
        alerts = []
        got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
        assert got == []
        assert len(alerts) == 1
        assert alerts[0]["reason"] == "silent_drop"
        assert set(alerts[0]["dropped_items"]) == {"우유", "땅콩"}


def test_silent_drop_when_replacing_allergy_with_non_allergy_or_unknown_items():
    """[TEST] 기존 알레르기 행을 알레르기 아닌 메모나 품목 미정 메모로 덮어쓰려 하면 차단해요."""
    body = "[TEST] 간식 챙겨 주세요."
    for raw_structured in (dict(category="일반"), dict(category="알레르기", items=None)):
        alerts = []
        got = list(parent_candidates([dict(
            kind="care_note", content="[TEST] 간식 챙겨 주세요.", structured=raw_structured, replaces=1,
        )], body, ["마루"], EXISTING, alerts=alerts))
        assert got == []
        assert alerts and alerts[0]["reason"] == "silent_drop"


def test_remove_one_item_requires_explicit_removal_and_verbatim_quote():
    """[TEST] 하나만 빼기: '땅콩은 이제 괜찮대요'로 원문 근거가 있으면 땅콩만 빼고 우유를 남겨요."""
    body = "[TEST] 땅콩은 이제 괜찮대요"
    raw = [dict(
        kind="care_note",
        content="우유 알레르기가 있어요.",
        structured=dict(
            category="알레르기", items=["우유"], removed=["땅콩"],
            removed_quote="땅콩은 이제 괜찮대요",
        ),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["items"] == ["우유"]
    assert got[0]["structured"]["removed"] == ["땅콩"]
    assert "우유" in got[0]["content"] and "땅콩" not in got[0]["content"]

    # 원문 근거가 없는 제거는 조용한 누락으로 막아요.
    bad_alerts = []
    bad = list(parent_candidates([dict(
        kind="care_note", content="우유 알레르기가 있어요.",
        structured=dict(category="알레르기", items=["우유"], removed=["땅콩"], removed_quote="없는 문장"),
        replaces=1,
    )], body, ["마루"], EXISTING, alerts=bad_alerts))
    assert bad == [] and bad_alerts and bad_alerts[0]["reason"] == "silent_drop"


def test_replace_one_item_keeps_untouched_item_and_blocks_partial_loss():
    """[TEST] 바꾸기: 우유를 달걀로 바꾸면 땅콩은 유지되고, 땅콩까지 빠지면 차단해요."""
    body = "[TEST] 우유 말고 달걀 알레르기로 바꿔 주세요"
    raw = [dict(
        kind="care_note",
        content="땅콩, 달걀 알레르기가 있어요.",
        structured=dict(
            category="알레르기", items=["땅콩", "달걀"], removed=["우유"],
            removed_quote="우유 말고 달걀 알레르기로 바꿔 주세요",
        ),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["items"] == ["땅콩", "달걀"]

    # 바꾸기에서 언급 없는 땅콩이 빠지면 차단
    dropped_alerts = []
    dropped = list(parent_candidates([dict(
        kind="care_note",
        content="달걀 알레르기가 있어요.",
        structured=dict(
            category="알레르기", items=["달걀"], removed=["우유"],
            removed_quote="우유 말고 달걀 알레르기로 바꿔 주세요",
        ),
        replaces=1,
    )], body, ["마루"], EXISTING, alerts=dropped_alerts))
    assert dropped == [] and dropped_alerts[0]["dropped_items"] == ["땅콩"]


def test_clear_all_allergies_creates_explicit_clear_candidate():
    """[TEST] 모두 나았다는 말: 기존 항목 전체가 removed + 원문 근거와 함께 오면 전체 해제 확인 후보를 만들어요."""
    body = "[TEST] 이제 알레르기 다 나았대요"
    raw = [dict(
        kind="care_note",
        content="알레르기 해제",
        structured=dict(
            category="알레르기", items=[], removed=["우유", "땅콩"],
            removed_quote="이제 알레르기 다 나았대요",
        ),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["clear_allergy"] is True
    assert got[0]["structured"]["items"] == []
    assert got[0]["structured"]["removed"] == ["우유", "땅콩"]
    assert "우유" in got[0]["content"] and "땅콩" in got[0]["content"]


def test_ambiguous_allergy_message_never_drops_and_asks_parent():
    """[TEST] 애매한 말('우유는 조금은 괜찮아요'): 기존 우유를 빼지 않고 보호자 확인 안내만 남겨요."""
    body = "[TEST] 우유는 조금은 괜찮아요"
    raw = [dict(
        kind="care_note",
        content="우유, 땅콩 알레르기가 있어요.",
        structured=dict(
            category="알레르기", items=["우유", "땅콩"], removed=[],
            ambiguous=["우유"],
        ),
        replaces=1,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], EXISTING, alerts=alerts))
    assert got == []
    assert len(alerts) == 1
    assert alerts[0]["reason"] == "ambiguous"
    assert alerts[0]["ambiguous_items"] == ["우유"]


def test_hallucinated_food_item_not_in_existing_or_body_is_rejected():
    """[TEST] 원문에도 기존 기억에도 없는 새우를 AI가 지어내면 차단해요."""
    body = "[TEST] 달걀도 못 먹어요"
    alerts = []
    got = list(parent_candidates([dict(
        kind="care_note",
        content="우유, 땅콩, 새우 알레르기가 있어요.",
        structured=dict(category="알레르기", items=["우유", "땅콩", "새우"]),
        replaces=1,
    )], body, ["마루"], EXISTING, alerts=alerts))
    assert got == [] and alerts and alerts[0]["reason"] == "invalid_items"


def test_first_allergy_preserves_all_mentioned_foods_without_losing_context():
    """[TEST] 기존 알레르기가 없을 때도 '마루 알레르기 정보에 달걀을 추가해 주세요. 우유와 땅콩은 그대로 유지할게요.'가 세 품목 모두와 알레르기 맥락을 남겨요."""
    body = "[TEST] 마루 알레르기 정보에 달걀을 추가해 주세요. 우유와 땅콩은 그대로 유지할게요."
    raw = [dict(
        kind="care_note",
        content="달걀을 추가해 주세요.",
        structured=dict(category="알레르기", items=["우유", "땅콩", "달걀"]),
        replaces=None,
    )]
    alerts = []
    got = list(parent_candidates(raw, body, ["마루"], [], alerts=alerts))
    assert not alerts and len(got) == 1
    assert got[0]["structured"]["items"] == ["우유", "땅콩", "달걀"]
    assert all(food in got[0]["content"] for food in ("우유", "땅콩", "달걀"))
    assert "알레르기" in got[0]["content"]


def test_item_order_canonicalization_keeps_existing_order_for_dedupe():
    """[TEST] AI가 품목 순서를 바꿔 내더라도 기존 순서를 먼저 유지해 중복 후보를 막아요."""
    body = "[TEST] 달걀도 못 먹어요"
    raw = [dict(
        kind="care_note",
        content="달걀, 땅콩, 우유 알레르기가 있어요.",
        structured=dict(category="알레르기", items=["달걀", "땅콩", "우유"]),
        replaces=1,
    )]
    got, = parent_candidates(raw, body, ["마루"], EXISTING)
    assert got["structured"]["items"] == ["우유", "땅콩", "달걀"]
    assert got["content"] == "우유, 땅콩, 달걀 알레르기가 있어요."
