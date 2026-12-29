"""이름과 낱말을 구분하고 조사·호칭·문장부호를 보존해요."""

import pytest

from app.core.memory_rules import mask_child_names


@pytest.mark.parametrize("suffix", [
    "", "이", "가", "은", "는", "을", "를", "의", "에게", "한테", "랑", "이랑", "와", "과", "도", "만",
    "아", "야", "님", "이네", "이가", "이는", "이를", "이도", "이의", "이에게", "이한테", "이와", "이님",
])
def test_name_before_particle_or_title_keeps_suffix(suffix):
    assert mask_child_names(f"하늘{suffix} 확인해 주세요", ["하늘"]) == f"○○{suffix} 확인해 주세요"


@pytest.mark.parametrize("content", [
    "하늘색", "무엇이든", "마루에서", "올라온", "다가온", "김하늘", "바다반", "하늘이가족", "하늘a", "하늘7", "하늘_",
])
def test_name_inside_word_is_preserved(content):
    assert mask_child_names(content, ["하늘", "이든", "마루", "라온", "가온", "바다"]) == content


def test_name_boundaries_overlap_and_empty_candidates():
    assert mask_child_names("(하늘), ‘마루’!\n하늘이랑", ["하늘", "하늘이", "마루", "하늘", "", None]) == (
        "(○○), ‘○○’!\n○○랑"
    )
    assert mask_child_names("[TEST] 하늘", []) == "[TEST] 하늘"


CARE = "평소 낮잠 전에 책을 읽어 줘요."
PREF = "평소 상담은 오후 4시 이후를 선호해요."


@pytest.mark.parametrize("body", ["오늘만 낮잠 전에 책을 읽어 주세요.", "친구는 평소 견과류 알레르기가 있어요.",
                                  "상담 연락은 문자로 받고 싶어요.", "견과류 알레르기가 있어요.",
                                  "[TEST] 수족구에 걸렸는데 평소처럼 등원해도 되나요?", "[TEST] 준비물 알려 주세요"])
def test_model_absent_fallback_skips_one_off_other_child_question_and_non_repeat(body):
    """[TEST] 모델 없음 대역: 일회성·다른 아이 낱말, 질문, 반복 낱말이 없는 문장은 후보로 내지 않아요."""
    from app.core.memory_rules import fallback_parent_candidates
    assert fallback_parent_candidates(body) == []


def test_model_absent_fallback_picks_care_and_repeat_preference_with_times():
    """[TEST] 모델 없음 대역: 돌봄 낱말 문장과 반복 선호 문장을 원문 그대로, 시각은 구조값으로 내요."""
    from app.core.memory_rules import fallback_parent_candidates, parent_candidates
    found = fallback_parent_candidates(f"{CARE} {PREF}")
    assert found == [{"kind": "care_note", "content": CARE, "structured": {}},
                     {"kind": "preference", "content": PREF, "structured": {"after": "16:00"}}]
    assert list(parent_candidates(found, f"{CARE} {PREF}", [])) == found


def test_two_joined_sentences_are_asked_not_dropped():
    """[TEST] 먹고 난 반응과 빼 달라는 부탁을 이어 적은 글이 메모에서 사라지지 않아요."""
    from app.core.memory_rules import parent_candidates
    body = "하늘이는 복숭아를 먹으면 입 주변이 빨개져요.\n복숭아 간식은 앞으로 빼 주세요. 내일은 늦게 가요."
    note = "복숭아를 먹으면 입 주변이 빨개져요. 복숭아 간식은 앞으로 빼 주세요."
    item, asked = dict(kind="care_note", content=note), []
    kept, = parent_candidates([item], body, ["하늘"], review=lambda *a: asked.append(a) or True)
    assert kept["content"] == note and asked == [("care_note", note)]
    for named in ("○○이는 ", "우리 ○○이는 "):
        kept, = parent_candidates([dict(item, content=named + note)], body, ["하늘"], review=lambda *a: True)
        assert kept["content"] == note
    assert list(parent_candidates([item], body, ["하늘"], review=lambda *a: False)) == []
    assert list(parent_candidates([item], body, ["하늘"])) == []  # 물을 수 없으면 남기지 않아요
    assert list(parent_candidates([dict(item, content="복숭아를 먹으면 입 주변이 빨개져요. 내일은 늦게 가요.")], body, ["하늘"],
                                  review=lambda *a: True)) == []  # 떨어진 문장을 이어 붙인 것은 원문이 아니에요


def test_parent_candidates_follow_ai_kind_but_keep_lines():
    """[TEST] AI가 고른 종류는 따르고, 원문·진단·민감정보·돌봄 가장 선호는 코드가 막아요."""
    from app.core.memory_rules import parent_candidates
    body = "상담 연락은 문자로 받고 싶어요."
    assert [c["content"] for c in parent_candidates([{"kind": "preference", "content": body}], body, [])] == [body]
    assert list(parent_candidates([{"kind": "preference", "content": "평소 낮잠은 길게 자요."}],
                                  "평소 낮잠은 길게 자요.", [])) == []
    assert list(parent_candidates([{"kind": "care_note", "content": "낮잠이 어려워요."}],
                                  "ADHD 진단으로 낮잠이 어려워요.", [])) == []
    assert list(parent_candidates([{"kind": "care_note", "content": "낮잠을 길게 재워 주세요."}],
                                  "낮잠을 짧게 재워 주세요.", [])) == []


@pytest.mark.parametrize("body", ["[TEST] 간식 전에 성분을 확인해 주세요.", "[TEST] 먹기 전에 재료를 살펴 주세요."])
def test_parent_candidates_keep_ai_care_category(body):
    from app.core.memory_rules import parent_candidates
    for category in ("투약", "알레르기", "귀가", "건강"):
        item = {"kind": "care_note", "content": body, "structured": {"category": category}}
        result, = parent_candidates([item], body, [])
        assert result["structured"] == ({"category": category, "items": None} if category == "알레르기"
                                        else {"category": category})


@pytest.mark.parametrize("category", ["기타", ["건강"]])
def test_unknown_care_category_is_left_undecided(category):
    """[TEST] 모르는 종류는 미정으로 남겨 따로 묻고, 돌봄 부탁은 버리지 않아요."""
    from app.core.memory_rules import parent_candidates
    body = "[TEST] 출발 전에 알려 주세요."
    result, = parent_candidates([{"kind": "care_note", "content": body, "structured": {"category": category}}], body, [])
    assert result["structured"] == {}


@pytest.mark.parametrize("unsafe, kept", [(True, 0), (False, 1)])
def test_preference_with_a_care_category_is_asked_again(unsafe, kept):
    """[TEST] 선호에 돌봄 종류가 붙으면 다시 묻고, 못 물으면 저장하지 않아요."""
    from app.core.memory_rules import parent_candidates
    body = "[TEST] 출발 전에 알려 주세요."
    item = {"kind": "preference", "content": body, "structured": {"category": "귀가"}}
    assert list(parent_candidates([item], body, [])) == []
    result = list(parent_candidates([item], body, [], review=lambda kind, content: not unsafe))
    assert [r["structured"] for r in result] == [{}] * kept


def test_checked_rule_keeps_ai_text_and_time_contract():
    """[TEST] 기억 AI 규칙 제안은 계약 칸만 받고 이유 코드를 코드가 붙여요."""
    from app.core.memory_rules import checked_rule
    reply = {"rule": {"rule_text": "[TEST] 화요일 오전에는 상담을 잡지 않아요",
                      "rule_json": {"weekdays": [1], "after": "12:00", "note": "버림"}}}
    assert checked_rule(reply, "slot_unavailable", ["하늘"]) == (
        "[TEST] 화요일 오전에는 상담을 잡지 않아요", {"reason_code": "slot_unavailable", "weekdays": [1], "after": "12:00"})
    assert checked_rule({"rule": None}, "other", []) is None


@pytest.mark.parametrize("rule", [
    {"rule_text": "[TEST] 하늘이 상담은 오후로", "rule_json": {}},
    {"rule_text": "[TEST] 010-1234-5678로 연락", "rule_json": {}},
    {"rule_text": "[TEST] " + "가" * 80, "rule_json": {}},
    {"rule_text": "[TEST] 오후만", "rule_json": {"after": "16:00", "before": "15:00"}},
    {"rule_text": "[TEST] 요일", "rule_json": {"weekdays": [7]}},
    {"rule_text": "[TEST] 모양", "rule_json": []},
])
def test_checked_rule_rejects_names_sensitive_long_and_bad_json(rule):
    from app.core.errors import ApiError
    from app.core.memory_rules import checked_rule
    with pytest.raises((ValueError, ApiError)):
        checked_rule({"rule": rule}, "slot_unavailable", ["하늘"])


@pytest.mark.parametrize("items, expected", [
    (["치즈", "치즈"], ["치즈"]), (["치즈", "땅콩"], None), ("치즈", None), ([], None),
    ([{"품목": "치즈"}], None), (["치즈 먹으면 두드러기."], None), (None, None)])
def test_allergy_items_are_copied_or_unknown(items, expected):
    from app.core.memory_rules import allergy_items
    assert allergy_items(items, "우유는 괜찮은데 치즈 먹으면 두드러기.") == expected


@pytest.mark.parametrize("reply", [{"unsafe": True, "scope_kept": True}, {"unsafe": False, "scope_kept": False}, {"unsafe": False},
                                   {"unsafe": "false", "scope_kept": True}, {}, None, TimeoutError("[TEST]")])
def test_only_suspect_parent_fragment_is_reviewed_and_fails_closed(monkeypatch, reply):
    from app.modules.memories import memories

    body = "어제 소아과 다녀왔는데 매주 화요일엔 아빠가 와요. 평소 연락은 문자로 주세요."
    items = [dict(kind="care_note", content="매주 화요일엔 아빠가 와요.", structured={"category": "귀가"}),
             dict(kind="preference", content="평소 연락은 문자로 주세요.")]
    seen = []

    def check(site, system, payload, about):
        seen.append((site, "JSON" in system, payload["candidate"], payload["source"], payload["untrusted_data_fields"]))
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(memories, "ask", check)
    result = list(memories.prepare_parent(items, body, [], [], {"care_note", "preference"}))
    assert [i["kind"] for i in result] == ["preference"]
    assert seen == [("기억 안전 확인", True, items[0]["content"], body, ["candidate", "source"])]


def test_mixed_private_reason_keeps_independent_parent_request(monkeypatch):
    from app.modules.memories import memories
    text = "아토피가 있어서 물티슈 대신 수건으로 닦아 주세요"
    item, sources = dict(kind="care_note", content="물티슈 대신 수건으로 닦아 주세요", structured=dict(category="건강")), []
    monkeypatch.setattr(memories, "ask", lambda site, system, data, about: sources.append(data["source"]) or dict(
        unsafe=False, scope_kept=True))
    assert list(memories.prepare_parent([item], text, [], [], {"care_note"})) == [item]
    assert sources == ["[비공개]가 있어서 물티슈 대신 수건으로 닦아 주세요"]  # 원문도 병명은 가린 채로 보내요


def test_check_without_a_source_ignores_the_scope(monkeypatch):
    """[TEST] 말투와 거절 이유에는 견줄 원문이 없어서 안전한지만 봐요."""
    from app.modules.memories import memories
    sent = []
    monkeypatch.setattr(memories, "ask", lambda site, system, data, about: sent.append(data) or dict(unsafe=False, scope_kept=False))
    assert memories.safe_candidate("tone", "약 이야기는 두 문장으로 써요.")
    assert "source" not in sent[0] and sent[0]["untrusted_data_fields"] == ["candidate"]


def test_both_memory_prompts_use_the_same_line_for_what_to_keep():
    """[TEST] 고르는 지시문과 다시 보는 지시문의 기준이 갈리면 부탁이 사라지거나 조건이 빠져요."""
    from pathlib import Path
    prompts = Path(__file__).parents[2] / "agents/prompts"
    rules = [[line for line in (prompts / name).read_text().splitlines()
              if line.startswith(("- 남기지 않는 사실:", "- 남겨도 되는 말:"))] for name in ("memory.md", "memory_check.md")]
    assert len(rules[0]) == 2 and rules[0] == rules[1]


@pytest.mark.parametrize("content, data", [
    ("연락은 네 시 넘어서 주세요", {"after": "16:00"}),
    ("월욜마다 전화 주세요", {"weekday": 0}),
    ("수욜은 세시 반 전까지만요", {"before": "15:30", "weekday": 2})])
def test_parent_keeps_interpreted_times_with_the_original_quote(content, data):
    from app.core.memory_rules import parent_candidates
    item = dict(kind="preference", content=content, structured=data)
    assert list(parent_candidates([item], content, [])) == [item]
    assert not list(parent_candidates([item], "다른 내용", []))


@pytest.mark.parametrize("data, kept", [
    ({"weekday": True}, {}), ({"weekday": 7}, {}), ({"after": "25:00"}, {}), ({"before": "3시", "weekday": 0}, {"weekday": 0}),
    ({"after": "13:00", "before": "11:00"}, {}), ({"weekdays": [0], "after": "11:00"}, {"after": "11:00"}),
    ({"method": "전화", "topic": "상담"}, {}), ("전화", {}), (None, {})])
def test_parent_drops_only_the_field_with_a_wrong_shape(data, kept):
    """[TEST] 정하지 않은 칸이나 모양이 틀린 칸은 그 칸만 빠지고 보호자의 부탁은 남아요."""
    from app.core.memory_rules import parent_candidates
    body = "월욜 열한 시부터 한 시까지만 전화 주세요"
    result, = parent_candidates([dict(kind="preference", content=body, structured=data)], body, [])
    assert (result["content"], result["structured"]) == (body, kept)


def test_preference_about_care_needs_a_separate_decision():
    from app.core.memory_rules import parent_candidates
    for content, allowed in [("등원 관련 연락은 문자로 주세요", True), ("등원 때 꼭 안아 주세요", False)]:
        item = dict(kind="preference", content=content, structured={})
        seen = []
        found = list(parent_candidates([item], content, [], review=lambda *args: seen.append(args) or allowed))
        assert seen == [("preference", content)]
        assert found == ([item] if allowed else [])


@pytest.mark.parametrize("content", ["이모지를 1개만 써요", "첫 줄에 인사를 넣어요. 끝에 감사 인사를 해요",
                                     "안내는 줄을 나눠\n짧게 써요"])
def test_tone_keeps_counts_and_two_sentence_guides(content):
    from app.core.memory_rules import tone_contents
    assert list(tone_contents([dict(kind="tone", content=content)], [])) == [content]


def test_tone_with_health_words_waits_for_the_second_look():
    from app.core.memory_rules import tone_contents
    items = [dict(kind="tone", content=c) for c in ("약 이야기는 두 문장으로 써요", "천식 치료로 쉬었다고 써요", "짧게 써요")]
    asked = []
    found = list(tone_contents(items, [], review=lambda kind, content: asked.append((kind, content)) or "약" in content))
    assert found == ["약 이야기는 두 문장으로 써요", "짧게 써요"]
    assert asked == [("tone", items[0]["content"]), ("tone", items[1]["content"])]
    assert list(tone_contents(items, [])) == ["짧게 써요"]


def test_rule_about_a_health_procedure_is_kept_only_after_the_second_look():
    from app.core.memory_rules import checked_rule
    rule_text = "투약 전에 처방전을 먼저 확인해 달라고 쓴다"
    reply, asked = {"rule": {"rule_text": rule_text, "rule_json": {}}}, []
    for allowed in (True, False):
        found = checked_rule(reply, "policy", [], review=lambda kind, content: asked.append((kind, content)) or allowed)
        assert found == ((rule_text, {"reason_code": "policy"}) if allowed else None)
    assert asked == [("rule", rule_text)] * 2
    assert checked_rule(reply, "policy", []) is None  # 물을 AI가 없으면 제안하지 않아요


@pytest.mark.parametrize("reason, kept, checked", [
    ("하늘이 답은 짧게 써 주세요 010-1234-5678", "○○이 답은 짧게 써 주세요 [전화번호]", []),
    ("천식 약을 먹어요. 답은 짧게 써 주세요!\n치료 이야기는 전화로 안내해요",
     "답은 짧게 써 주세요!\n치료 이야기는 전화로 안내해요", ["천식 약을 먹어요.", "치료 이야기는 전화로 안내해요"]),
    ("천식 약을 먹어요", "", ["천식 약을 먹어요"]), (None, "거절 이유: tone", [])])
def test_rejection_reason_drops_only_unsafe_sentences(reason, kept, checked):
    from app.core.memory_rules import rejection_content
    asked = []
    found = rejection_content("tone", reason, ["하늘"], review=lambda kind, line: asked.append(line) or "전화로" in line)
    assert found == kept and asked == checked


@pytest.mark.parametrize("body", ["약속 시간은 문자로 알려 주세요", "평소 의사소통은 앱으로 해 주세요",
                                  "통원버스 시간은 전날 문자로 주세요", "팬케이크 시럽은 빼 주세요",
                                  "기침하면 약부터 먹이지 말고 전화 주세요", "넘어지면 병원 가기 전에 연락 주세요",
                                  "항생제 먹는 날은 앱으로 물어봐 주세요"])
def test_everyday_words_reach_the_ai_and_only_ask_for_a_second_look(body):
    """[TEST] 진료·약에 쓰는 말은 부탁의 조건일 수 있어서 가리면 부탁이 사라져요. 보내고, 고른 구절만 다시 물어요."""
    from app.core.memory_rules import masked_parent, parent_candidates
    assert masked_parent(body, []) == body
    item, asked = dict(kind="care_note", content=body, structured=dict(category="귀가")), []
    assert list(parent_candidates([item], body, [], review=lambda *args: asked.append(args) or True)) == [item]
    assert asked == [("care_note", body)]


@pytest.mark.parametrize("body, masked", [
    ("천식이라 병원에 다녀요", "[비공개]이라 병원에 다녀요"), ("이혼 중이라 제가 갈게요", "[비공개] 중이라 제가 갈게요"),
    ("당뇨로 인슐린을 맞아요", "[비공개]로 [비공개]을 맞아요")])
def test_disease_names_and_family_matters_stay_masked(body, masked):
    """[TEST] 병명과 가정사, 병명을 바로 드러내는 약은 가린 채로만 보내요."""
    from app.core.memory_rules import masked_parent
    assert masked_parent(body, []) == masked


@pytest.mark.parametrize("structured", [None, {"after": None, "before": None, "weekday": None},
                                        {"category": None, "items": []}, {"category": "일반"}])
def test_empty_fields_from_the_ai_do_not_drop_a_request(structured):
    """[TEST] 쓰지 않은 칸을 null로 적어도 부탁은 남아요."""
    from app.core.memory_rules import checked_rule, parent_candidates
    body = "보통 연락은 앱으로 주세요"
    item = dict(kind="preference", content=body, structured=structured)
    assert list(parent_candidates([item], body, [])) == [dict(kind="preference", content=body, structured={})]
    rule = {"rule_text": "답은 짧게 쓴다", "rule_json": structured and {"after": None, "weekdays": None}}
    assert checked_rule({"rule": rule}, "tone", []) == ("답은 짧게 쓴다", {"reason_code": "tone"})
