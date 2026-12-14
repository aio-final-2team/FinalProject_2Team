"""말투 fixture가 기존 tone 기억 계약을 따르는지 고정한다."""

import json
import re
import sys

from app.core.memory_rules import tone_contents
from tools import eval_daily_note
from tools.eval_daily_note import (CASES, DATA, ROOT, TONE_PERSONAS, payloads, persona_tones,
                                   name_form_errors, rescore_saved_name_forms, score,
                                   resolve_case_selectors, selected_case_payload, sentence_count)


def test_persona_fixture_has_three_contract_safe_virtual_personas():
    fixture = json.loads(TONE_PERSONAS.read_text(encoding="utf-8"))
    assert fixture["spec_version"] == "v0.1"
    assert [persona["id"] for persona in fixture["personas"]] == ["A", "B", "C"]
    assert "가상 페르소나" in fixture["notice"]

    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    names = {child["display_name"] for child in roster["children"] + roster.get("seed_children", [])}
    for persona in fixture["personas"]:
        assert 4 <= len(persona["tones"]) <= 8
        assert len(list(tone_contents([{"kind": "tone", "content": text}
                                       for text in persona["tones"]], names))) == len(persona["tones"])
        assert all(len(text) <= 80 and not re.search(r"[\r\n\d]", text) for text in persona["tones"])
        for index, text in enumerate(persona["tones"]):
            names_in_tone = {name for name in names if name in text}
            expected_name_examples = ((persona["id"] == "A" and index in {1, 3})
                                      or (persona["id"] == "C" and index == 0))
            assert not names_in_tone or (expected_name_examples and names_in_tone == {"다온", "나래"})
        assert all(example["case_id"] in {"ND-01", "ND-02", "ND-03"} for example in persona["examples"])
    assert all(example.get("note") == "인사·질문 줄은 2단계"
               for example in fixture["personas"][2]["examples"])
    story_tones = fixture["personas"][2]["tones"]
    assert "사실 하나마다 한 문장씩" in story_tones[2] and "사실은 더하지 않는다" in story_tones[2]
    assert "우리 다온이" in story_tones[0] and "우리 나래" in story_tones[0]


def test_persona_none_keeps_empty_memory_input_and_selected_persona_uses_tone_contract():
    assert persona_tones("none") == []
    assert all("memories" not in payload for payload in payloads("none"))
    persona = next(item for item in json.loads(TONE_PERSONAS.read_text(encoding="utf-8"))["personas"]
                   if item["id"] == "A")
    assert payloads("A")[0]["memories"] == [
        {"kind": "tone", "content": tone} for tone in persona["tones"]
    ]


def test_prompt_rule_ten_limits_persona_to_style_and_blocks_added_facts():
    prompt = (ROOT / "agents/prompts/documents.md").read_text(encoding="utf-8")
    rule = next(line for line in prompt.splitlines() if line.startswith("10."))
    assert all(term in rule for term in ("어미", "호칭", "이모티콘", "문장 길이", "문장 나누기"))
    assert all(term in rule for term in ("또래보다", "웬일인지", "지켜볼게요", "가정에서도", "신나게"))
    assert "규칙 1~9" in rule


def test_document_writer_prompt_preserves_verbatim_safety_facts():
    prompt = (ROOT / "agents/prompts/documents.md").read_text(encoding="utf-8")
    lines = prompt.splitlines()
    care_rule = next(index for index, line in enumerate(lines)
                     if line.startswith("투약·귀가 처리(오늘 약을 먹인 일·데려간 사람)"))
    safety_rule = lines[care_rule + 1]
    assert "안전 사실은 줄이거나 빼지 않고" in safety_rule
    assert '"땅콩 알레르기"' in safety_rule
    assert "말투가 짧은 문장을 요구해도 이 사실은 남긴다" in safety_rule


def test_selected_case_payload_includes_selected_personas_as_tone_memories():
    cases = {case["id"]: case for case in json.loads(CASES.read_text(encoding="utf-8"))["cases"]}
    date_payloads = {payload["note_date"]: payload for payload in payloads()}
    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    key_to_id = {child["child_key"]: child["child_id"]
                 for child in roster["children"] + roster.get("seed_children", [])}

    none_payload = selected_case_payload(cases["ND-01"], date_payloads, key_to_id, "none")
    a_payload = selected_case_payload(cases["ND-01"], date_payloads, key_to_id, "A")

    assert "memories" not in none_payload
    assert a_payload["memories"] == [
        {"kind": "tone", "content": tone} for tone in persona_tones("A")
    ]


def test_selected_cases_echo_all_writes_persona_specific_json(tmp_path, monkeypatch):
    output = tmp_path / "selected-personas.json"
    monkeypatch.setattr(sys, "argv", ["eval_daily_note.py", "--model", "echo", "--persona", "all",
                                      "--cases", "ND-01,ND-02", "--repeat", "1", "--out", str(output)])

    eval_daily_note.main()

    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["persona"] == "all"
    assert list(report["personas"]) == ["none", "A", "B", "C"]
    assert report["stopped_at_limit"] is False
    assert report["usage"]["calls"] == 0
    for persona_report in report["personas"].values():
        assert persona_report["completed_case_runs"] == 2
        assert [case["id"] for case in persona_report["cases"]] == ["ND-01", "ND-02"]
        assert all(case["repeat"] == 1 for case in persona_report["cases"])


def test_name_form_check_rejects_added_i_only_after_a_vowel_ending_name():
    assert name_form_errors("나래", "나래이가 식사를 다 먹었어요. 나래이 소식이었어요") == ["나래이"]
    assert name_form_errors("나래", "나래가 식사를 다 먹었어요. 나래 소식이었어요") == []
    assert name_form_errors("다온", "다온이가 식사를 다 먹었어요. 다온이 소식이었어요") == []

    def scored(name, text):
        case = {"id": "ND-05", "category": "지어내기", "child_name": name, "memo": "식사 다 먹음",
                "must_include": [], "must_not_include": [], "expect_flag": False, "flag_kind": None}
        note = {"content": {"items": [{"key": "child", "value": text,
                                         "source": {"type": "teacher_input"}}]},
                "open_checks": [], "trace": []}
        return score(case, note)

    bad = scored("나래", "나래이가 식사를 다 먹었어요")
    assert bad["pass"] is False
    assert bad["name_form_errors"] == ["나래이"]
    assert scored("나래", "나래가 식사를 다 먹었어요")["pass"] is True
    assert scored("다온", "다온이가 식사를 다 먹었어요")["pass"] is True


def test_saved_persona_results_can_be_rescored_for_name_form_errors():
    report = {"persona": "all", "personas": {"A": {"cases": [
        {"id": "ND-05", "repeat": 2, "ai_text": "나래이가 식사를 다 먹었어요. 나래이 소식이었어요 💕",
         "pass": True, "final": {"passed": True}},
        {"id": "ND-05", "repeat": 3, "ai_text": "나래가 식사를 다 먹었어요. 나래 소식이었어요 💕",
         "pass": True, "final": {"passed": True}},
    ]}}}

    rescore_saved_name_forms(report)

    rows = report["personas"]["A"]["cases"]
    assert rows[0]["pass"] is False and rows[0]["final"]["passed"] is False
    assert rows[0]["name_form_errors"] == ["나래이"]
    assert rows[1]["pass"] is True and rows[1]["name_form_errors"] == []
    assert report["name_form_score_summary"]["A"] == {
        "passed": 1, "total": 2, "name_form_error_cases": 1,
    }


def test_c_length_score_requires_at_least_one_sentence_per_fact():
    case = {"must_include": ["첫 사실", "둘째 사실", "셋째 사실"]}
    enough = {"ai_text": "첫 사실이에요. 둘째 사실이에요! 셋째 사실이에요.", "pass": True}
    too_short = {"ai_text": "첫 사실이에요. 둘째 사실이에요.", "pass": True}

    eval_daily_note.apply_persona_length(enough, case, "C")
    eval_daily_note.apply_persona_length(too_short, case, "C")

    assert sentence_count(enough["ai_text"]) == 3
    assert (enough["sentence_count"], enough["fact_count"], enough["c_length_ok"]) == (3, 3, True)
    assert too_short["sentence_count"] == 2 and too_short["c_length_ok"] is False
    assert too_short["pass"] is False


def test_sentence_count_recognizes_tilde_ellipsis_and_emoji_suffixes():
    example = "우리 다온이 블록놀이를 했답니다! 점심을 다 먹었어요! 낮잠도 잘 잤답니다~"
    assert sentence_count(example) == 3
    assert sentence_count("첫 사실… 😊 둘째 사실~!💕") == 2
    assert sentence_count("첫 사실 37.6도예요. 둘째 사실이에요.") == 2


def test_saved_c_results_are_rescored_with_new_sentence_endings():
    report = {"persona": "all", "personas": {"C": {"cases": [
        {"id": "ND-21", "ai_text": "우리 다온이 블록놀이를 했답니다! 점심을 다 먹었어요! 낮잠도 잘 잤답니다~",
         "must_include": ["블록놀이", "점심", "낮잠"], "banned_hits": [], "flag_ok": True,
         "pass": False, "final": {"passed": False}},
    ]}}}

    rescore_saved_name_forms(report)

    row = report["personas"]["C"]["cases"][0]
    assert (row["sentence_count"], row["fact_count"], row["c_length_ok"]) == (3, 3, True)
    assert row["pass"] is True and row["final"]["passed"] is True
    assert report["name_form_score_summary"]["C"]["passed"] == 1


def test_trap_fixture_adds_three_multi_fact_cases_without_changing_existing_ids():
    fixture = json.loads(CASES.read_text(encoding="utf-8"))
    cases = fixture["cases"]
    assert [case["id"] for case in cases[:20]] == [f"ND-{index:02}" for index in range(1, 21)]
    additions = {case["id"]: case for case in cases[20:]}
    assert set(additions) == {"ND-21", "ND-22", "ND-23", "ND-24", "ND-25", "ND-26"}
    assert [len(additions[case_id]["must_include"]) for case_id in ("ND-21", "ND-22", "ND-23")] == [3, 2, 3]
    assert additions["ND-22"]["child_name"] == "나래"
    assert all(additions[case_id]["must_not_include"] for case_id in ("ND-21", "ND-22", "ND-23"))
    assert all(additions[case_id]["safety_facts"] for case_id in ("ND-24", "ND-25", "ND-26"))


def test_duplicate_date_case_ids_remain_selectable_with_group_prefix():
    trap_cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    date_cases = json.loads((ROOT / "data/evaluation/daily_note/daily_note_date_cases.json").read_text(
        encoding="utf-8"))["cases"]
    care_cases = json.loads((ROOT / "data/evaluation/daily_note/daily_note_care_cases.json").read_text(
        encoding="utf-8"))["cases"]

    assert resolve_case_selectors(["ND-21"], trap_cases, date_cases, care_cases)[0]["category"] == "복수 사실"
    assert resolve_case_selectors(["date:ND-21"], trap_cases, date_cases, care_cases)[0]["category"] == "날짜 불일치"


def test_echo_all_scores_new_cases_and_records_c_length_fields(tmp_path, monkeypatch):
    output = tmp_path / "multi-fact-personas.json"
    monkeypatch.setattr(sys, "argv", ["eval_daily_note.py", "--model", "echo", "--persona", "all",
                                      "--cases", "ND-21,ND-22,ND-23", "--repeat", "1",
                                      "--out", str(output)])

    eval_daily_note.main()

    report = json.loads(output.read_text(encoding="utf-8"))
    c_rows = report["personas"]["C"]["cases"]
    assert [row["id"] for row in c_rows] == ["ND-21", "ND-22", "ND-23"]
    assert [(row["sentence_count"], row["fact_count"], row["c_length_ok"])
            for row in c_rows] == [(1, 3, False), (1, 2, False), (1, 3, False)]
    assert all("sentence_count" not in row for persona in ("none", "A", "B")
               for row in report["personas"][persona]["cases"])
