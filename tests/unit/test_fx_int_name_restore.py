"""[TEST] 이름 가림 사본의 모든 반환값은 기존 검사 전에 로컬 원문으로 복원해요."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.graphs.daily_note import _ChildModel, draft_daily_notes
from agents.llm import ModelError
from app.modules.requests.supervisor import RequestModel, SupervisorModel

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
    model = RequestModel(raw, NAMES[:-1], protected=("가온이",)) if boundary == "request" else _ChildModel(raw, PAYLOAD, CHILD)
    result = model.json("[TEST] 노을·긴바다", json.dumps(original))
    assert result == dict(text=BODY, items=[dict(quote=BODY)], harm_quote=BODY,
                          evidence=[dict(chunk_id="노을", quote=BODY)],
                          checks=[dict(problem=BODY, action=BODY)], questions=[BODY])
    assert original == before


@pytest.mark.parametrize("damage", ["truncate", "renumber", "erase_identity", "anonymous"])
@pytest.mark.parametrize("boundary", ["request", "note"])
def test_unrecoverable_placeholder_uses_existing_model_error(boundary, damage):
    def respond(system, user):
        value = json.loads(user)["body"]
        damaged = {"truncate": value.replace("⟫", ""), "renumber": value.rsplit(":", 1)[0] + ":999⟫",
                   "erase_identity": value.replace("⟪아이:", "⟪"), "anonymous": "○○가 놀았어요."}[damage]
        return dict(text=damaged)

    raw = SimpleNamespace(json=respond)
    model = RequestModel(raw, ["노을"]) if boundary == "request" else _ChildModel(raw, PAYLOAD, CHILD)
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
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: model)
    monkeypatch.setattr(supervisor, "request_names", lambda _: ["가온"])
    supervisor.classify_scoped(dict(type="inquiry", child_name="가온이"), body)
    assert seen[0]["body"].startswith("[TEST] 가온이가 ")
    assert "가온에게" not in seen[0]["body"]
