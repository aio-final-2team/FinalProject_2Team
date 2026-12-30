"""[TEST] 이름 가림 사본의 모든 반환값은 기존 검사 전에 로컬 원문으로 복원해요."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.ask import About, Door
from agents.guardrails.child_names import PROMPT
from agents.graphs.daily_note import _ChildModel, draft_daily_notes
from agents.llm import ModelError
from app.modules.requests.supervisor import SupervisorModel

NAMES = ["노을", "긴바다", "가온", "가온이"]
BODY = "[TEST] 가온이가 노을이에게서 긴바다와 놀았어요. 노을이랑은 또 만나요."
CHILD = dict(child_id="own", display_name="가온이", memo=BODY)
PAYLOAD = dict(roster_names=NAMES, children=[CHILD], activities="블록 놀이", note_date="2026-12-17")


@pytest.mark.parametrize("boundary", ["request", "note"])
def test_every_nested_result_restores_distinct_names_and_keeps_reference_ids(boundary):
    original = dict(body=BODY, chunks=[dict(chunk_id="노을", content=BODY)])
    before = deepcopy(original)

    def respond(system, user):
        data = json.loads(user)
        assert "노을" not in system + data["body"] + data["chunks"][0]["content"]
        assert "긴바다" not in system + data["body"] + data["chunks"][0]["content"]
        assert "가온이가" in data["body"]
        assert data["chunks"][0]["chunk_id"] == "노을"
        return dict(text=data["body"], items=[dict(quote=data["body"])], harm_quote=data["body"],
                    evidence=[dict(chunk_id="노을", quote=data["chunks"][0]["content"])],
                    checks=[dict(problem=data["body"], action=data["body"])], questions=[data["body"]])

    raw = SimpleNamespace(json=respond)
    model = Door("답 쓰기", About(NAMES[:-1], ("가온이",)), model=raw) if boundary == "request" else _ChildModel(raw, PAYLOAD, CHILD)
    result = model.json("[TEST] 노을·긴바다", json.dumps(original))
    assert result == dict(text=BODY, items=[dict(quote=BODY)], harm_quote=BODY,
                          evidence=[dict(chunk_id="노을", quote=BODY)],
                          checks=[dict(problem=BODY, action=BODY)], questions=[BODY])
    assert original == before


@pytest.mark.parametrize("damage", ["truncate", "strip_brackets", "left_bracket", "renumber", "erase_identity", "anonymous"])
@pytest.mark.parametrize("boundary", ["request", "note"])
def test_bracket_damage_restores_and_unknown_identity_uses_model_error(boundary, damage):
    def respond(system, user):
        value = json.loads(user)["body"]
        damaged = {"truncate": value.replace("⟫", ""), "strip_brackets": value.replace("⟪", "").replace("⟫", ""),
                   "left_bracket": value.replace("⟪", ""),
                   "renumber": "⟪아이999⟫",
                   "erase_identity": value.replace("⟪아이", "⟪"), "anonymous": "○○가 놀았어요."}[damage]
        return dict(text=damaged)

    raw = SimpleNamespace(json=respond)
    model = Door("답 쓰기", About(["노을"]), model=raw) if boundary == "request" else _ChildModel(raw, PAYLOAD, CHILD)
    if damage in {"truncate", "strip_brackets", "left_bracket"}:
        assert model.json("[TEST]", json.dumps(dict(body="노을"))) == dict(text="노을")
    else:
        with pytest.raises(ModelError, match="자리표"):
            model.json("[TEST]", json.dumps(dict(body="노을")))


def test_restored_other_child_runs_original_note_check_without_tokens():
    model = SimpleNamespace(json=lambda system, user: dict(child=json.loads(user)["child_memo"]))
    checker = SimpleNamespace(json=lambda *args: dict(checks=[]))
    [note] = draft_daily_notes(PAYLOAD, model, checker, workers=1)
    assert note["content"]["items"][-1]["value"] == BODY
    assert any(check["kind"] == "other_child" for check in note["open_checks"])
    assert "⟪" not in str(note) and "○○" not in str(note)


def test_restored_supervisor_harm_quote_is_checked_against_local_body():
    def respond(system, user):
        return dict(harm_quote=json.loads(user)["body"], risk_level="uncertain")

    model = SupervisorModel(SimpleNamespace(json=respond), ["노을"], target={})
    result = model.json("[TEST]", json.dumps(dict(request_type="inquiry", body="노을이 밀어 멍이 있어요.")))
    assert result["harm_quote"] == "노을이 밀어 멍이 있어요."
    assert result["risk_level"] == "urgent"


def test_legacy_classification_protects_own_name_with_other_name_prefix(monkeypatch):
    from app.modules.requests import supervisor

    seen = []
    body = "[TEST] 가온이가 가온에게 물었어요."
    model = SimpleNamespace(json=lambda system, user: seen.append(json.loads(user)) or {})
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda _: model)
    monkeypatch.setattr(supervisor, "request_names", lambda _: ["가온"])
    supervisor.classify_scoped(dict(type="inquiry", child_name="가온이"), body)
    assert seen[0]["body"].startswith("[TEST] 가온이가 ")
    assert "가온에게" not in seen[0]["body"]


@pytest.mark.parametrize("literal", ["", "⟪아이1⟫", "아이1"])
def test_short_placeholders_do_not_collide_with_literal_input(literal):
    body = f"[TEST] {literal} 노을과 긴바다에게 물었어요."
    seen = []

    def respond(system, user):
        data = json.loads(user)
        seen.append(data)
        assert "노을" not in data["body"] and "긴바다" not in data["body"]
        assert literal in data["body"]
        if not literal:
            assert data["body"] == "[TEST]  ⟪아이2⟫과 ⟪아이1⟫에게 물었어요."
        return dict(text=data["body"])

    model = Door("답 쓰기", About(["노을", "긴바다"]), model=SimpleNamespace(json=respond))
    assert model.json("[TEST]", json.dumps(dict(body=body)))["text"] == body
    assert len(seen) == 1


def test_short_placeholders_check_system_and_nested_reference_input():
    original = dict(body="노을에게", nested=[dict(chunk_id="⟪아이2⟫", content="노을에게")])
    before = deepcopy(original)

    def respond(system, user):
        data = json.loads(user)
        assert system == f"[TEST] ⟪아이1⟫\n\n{PROMPT.read_text(encoding='utf-8')}"
        assert data == dict(body="⟪아이3⟫에게", nested=[dict(chunk_id="⟪아이2⟫", content="⟪아이3⟫에게")])
        return dict(text="[TEST] ⟪아이1⟫" + data["body"], evidence=[dict(chunk_id="⟪아이2⟫", quote=data["body"])])

    model = Door("답 쓰기", About(["노을"]), model=SimpleNamespace(json=respond))
    assert model.json("[TEST] ⟪아이1⟫", json.dumps(original)) == dict(
        text="[TEST] ⟪아이1⟫노을에게", evidence=[dict(chunk_id="⟪아이2⟫", quote="노을에게")])
    assert original == before


def test_unknown_short_placeholder_still_requires_human_review_with_literal_input():
    raw = SimpleNamespace(json=lambda *args: dict(text="⟪아이1⟫ ⟪아이999⟫"))
    with pytest.raises(ModelError, match="자리표"):
        Door("답 쓰기", About(["노을"]), model=raw).json("[TEST]", json.dumps(dict(body="⟪아이1⟫ 노을에게")))


def test_mixed_brackets_restore_whole_numbers_and_keep_model_inputs_identical():
    names = [f"가상{n:02}" for n in range(1, 19)]
    sent = []
    raw = SimpleNamespace(json=lambda *args: sent.append(args) or dict(text="아이1과 ⟪아이18⟫", nested=["⟪아이1", "아이18⟫"]))
    result = Door("답 쓰기", About(names), model=raw).json("[TEST]", json.dumps(dict(body=" ".join(names))))
    assert result == dict(text="가상01과 가상18", nested=["가상01", "가상18"])
    assert sent == [(f"[TEST]\n\n{PROMPT.read_text(encoding='utf-8')}", json.dumps(dict(body=" ".join(f"⟪아이{n}⟫" for n in range(1, 19))), ensure_ascii=False))]


@pytest.mark.parametrize("where", ["system", "body"])
@pytest.mark.parametrize("literal", ["아이 1명", "아이\t1명", "아이\n1명"])
def test_spaced_literal_number_is_reserved_before_masking(where, literal):
    def reply(system, user):
        body = json.loads(user)["body"]
        assert "⟪아이2⟫" in body and "⟪아이1⟫" not in body
        return dict(text=body.replace(literal, "아이1명"))

    system = f"[TEST] {literal}" if where == "system" else "[TEST]"
    body = f"{literal} 노을에게" if where == "body" else "노을에게"
    result = Door("답 쓰기", About(["노을"]), model=SimpleNamespace(json=reply)).json(system, json.dumps(dict(body=body)))
    assert result["text"] == body.replace(literal, "아이1명")


def test_bracketless_name_reaches_the_real_record_confirmation_card():
    from datetime import date
    from agents.graphs.gather import gather
    from app.modules.daily_records.offers import RecordOffers
    from app.modules.documents.tools import StaffToolbox

    today = date(2026, 12, 29)
    body = "하늘이가 블록으로 성을 쌓았어요."
    question = f"[TEST] {body} 오늘 관찰 기록으로 남겨줘."
    offer = RecordOffers(today, "teacher", question, [dict(id="kid-1", name="하늘", classroom_id="class-1")])
    box = StaffToolbox(lambda *_: pytest.fail("[TEST] 기록 전에 검색하지 않아요"), [offer])
    raw = SimpleNamespace(json=lambda *_: dict(calls=[dict(tool="add_record", args=dict(
        operation="create", child="아이1", body="아이1이가 블록으로 성을 쌓았어요.", date=""))], done=True))
    assert gather(question, box, Door("자료 찾기", About(["하늘"]), model=raw), today=today) == []
    assert len(box.actions) == 1 and box.actions[0]["steps"][0]["body"] == dict(
        child_id="kid-1", body=body, note_date="2026-12-29", once=True)


@pytest.mark.parametrize("reply,expected", [("아이1", ("ok", None)), ("아이999", ("failed", "name_restore"))])
def test_name_restoration_failure_updates_the_single_ai_run(monkeypatch, reply, expected):
    from agents.llm import OpenAIModel, reply_check
    from dataclasses import replace
    from app.core import ai_runs, config

    rows = []
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))  # 가짜 저장소에는 AI 기록 표가 없어요
    monkeypatch.setattr(ai_runs, "write", lambda sql, params: rows.append((sql, params)) or None)
    model = OpenAIModel("GATHER")
    monkeypatch.setattr(model, "_call", lambda *_: json.dumps(dict(child=reply)))
    scoped = Door("자료 찾기", About(["하늘"]), model=model)
    if expected[0] == "failed":
        with pytest.raises(ModelError, match="자리표"):
            scoped.json("[TEST]", json.dumps(dict(body="하늘에게")))
    else:
        assert scoped.json("[TEST]", json.dumps(dict(body="하늘에게"))) == dict(child="하늘")
    assert len(rows) == 1 and "INSERT INTO ai_runs" in rows[0][0]
    assert (rows[0][1]["outcome"], rows[0][1]["error"]) == expected
    assert "하늘" not in str(rows) and reply not in str(rows)
    assert reply_check.get() is None


@pytest.mark.parametrize("damage", [("", ""), ("⟫", ""), ("⟪", "")])
def test_family_placeholder_restores_like_other_children(damage):
    seen = []

    def respond(system, user):
        data = json.loads(user)
        seen.append(data["body"])
        return dict(text=data["body"].replace(*damage) if damage[0] else data["body"])

    model = Door("답 쓰기", About(["노을", "바다"], family=("바다",)), model=SimpleNamespace(json=respond))
    body = "[TEST] 바다도 입학 상담을 부탁드려요. 노을이와 놀았어요."
    assert model.json("[TEST]", json.dumps(dict(body=body)))["text"] == body
    assert "보호자의 다른 자녀" in seen[0] and "바다" not in seen[0] and "노을" not in seen[0]
    unknown = SimpleNamespace(json=lambda *_: dict(text="보호자의 다른 자녀99도 와요."))
    with pytest.raises(ModelError, match="자리표"):
        Door("답 쓰기", About(["바다"], family=("바다",)), model=unknown).json("[TEST]", json.dumps(dict(body="바다도 와요.")))


def test_model_is_told_a_hidden_word_may_not_be_a_child_and_the_teachers_words_come_back():
    """아이 이름과 글자가 같은 '바다'를 말없이 가려서, AI가 그린 바다를 같이 논 친구로 바꿔 썼어요."""
    memo, sent = "도윤이가 파란 물감으로 바다와 고래를 그렸어요.", []

    def write(system, user):
        sent.append((system, json.loads(user)))
        return dict(child=sent[-1][1]["child_memo"], requests=[])

    child = dict(child_id="own", display_name="도윤", memo=memo)
    note, = draft_daily_notes(dict(roster_names=["도윤", "바다"], children=[child], activities="그림", note_date="2026-12-17"),
                              writer=SimpleNamespace(json=write),
                              checker=SimpleNamespace(json=lambda system, user: dict(memo_has_other=True, checks=[], safety_omissions=[])))
    system, data = sent[0]
    assert "바다" not in str(data) and system.endswith(PROMPT.read_text(encoding="utf-8"))
    assert [line["value"] for line in note["content"]["items"] if line["key"] == "child"] == [memo]
    assert any("이름일 수 있는" in check["problem"] for check in note["open_checks"])  # 정말 친구 이름인지는 선생님이 봐요
    sent.clear()
    Door("답 쓰기", About(["바다"]), model=SimpleNamespace(json=lambda *args: sent.append(args) or {})).json("[TEST]", '{"body": "산책했어요"}')
    assert sent == [("[TEST]", '{"body": "산책했어요"}')]  # 가린 것이 없으면 덧붙이지 않아요


def test_name_never_goes_out_whatever_comes_before_or_after_it():
    """이름 뒤에 올 말을 목록으로 정해 두면 "단비네"·"서아예요"·"박단비"가 그대로 나가요."""
    body, sent = "단비하고 놀았대요. 서아예요, 단비네는요? 박단비가 그랬어요. 어제서아가울었어요. 새로운 놀이는 특별했어요.", []

    def reply(system, user):
        sent.append((system, json.loads(user)["body"]))
        return dict(text=sent[-1][1])

    model = Door("답 쓰기", About(["단비", "서아", "로운", "별", "이든"]), model=SimpleNamespace(json=reply))
    assert model.json("[TEST] 무엇이든 답해요", json.dumps(dict(body=body)))["text"] == body
    (system, seen), = sent
    assert not any(name in seen for name in ("단비", "서아"))
    assert "새⟪아이" in seen and "특별했어요" in seen  # 한 글자 이름은 낱말 첫머리에서만 봐요
    assert system.startswith("[TEST] 무엇이든 답해요")
