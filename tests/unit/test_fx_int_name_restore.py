"""[TEST] 이름 가림 사본의 모든 반환값은 기존 검사 전에 로컬 원문으로 복원해요."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.ask import About, Door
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


@pytest.mark.parametrize("damage", ["truncate", "strip_brackets", "renumber", "erase_identity", "anonymous"])
@pytest.mark.parametrize("boundary", ["request", "note"])
def test_unrecoverable_placeholder_uses_existing_model_error(boundary, damage):
    def respond(system, user):
        value = json.loads(user)["body"]
        damaged = {"truncate": value.replace("⟫", ""), "strip_brackets": value.replace("⟪", "").replace("⟫", ""),
                   "renumber": "⟪아이999⟫",
                   "erase_identity": value.replace("⟪아이", "⟪"), "anonymous": "○○가 놀았어요."}[damage]
        return dict(text=damaged)

    raw = SimpleNamespace(json=respond)
    model = Door("답 쓰기", About(["노을"]), model=raw) if boundary == "request" else _ChildModel(raw, PAYLOAD, CHILD)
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
        assert system == "[TEST] ⟪아이1⟫"
        assert data == dict(body="⟪아이3⟫에게", nested=[dict(chunk_id="⟪아이2⟫", content="⟪아이3⟫에게")])
        return dict(text=system + data["body"], evidence=[dict(chunk_id="⟪아이2⟫", quote=data["body"])])

    model = Door("답 쓰기", About(["노을"]), model=SimpleNamespace(json=respond))
    assert model.json("[TEST] ⟪아이1⟫", json.dumps(original)) == dict(
        text="[TEST] ⟪아이1⟫노을에게", evidence=[dict(chunk_id="⟪아이2⟫", quote="노을에게")])
    assert original == before


def test_unknown_short_placeholder_still_requires_human_review_with_literal_input():
    raw = SimpleNamespace(json=lambda *args: dict(text="⟪아이1⟫ ⟪아이999⟫"))
    with pytest.raises(ModelError, match="자리표"):
        Door("답 쓰기", About(["노을"]), model=raw).json("[TEST]", json.dumps(dict(body="⟪아이1⟫ 노을에게")))
