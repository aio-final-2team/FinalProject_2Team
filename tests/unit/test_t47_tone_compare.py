import json

import pytest

from agents.ask import About, Door
from tools.step4 import t47_tone_memory_compare as tool

CASE = tool.CASES[0]
CALLS = {"total": 4, "by_role": {"DOCUMENT": 1}}


def arm(draft, memories, *, about=True):
    doors = [{"site": "답 쓰기", "about_set": about, "memories": memories}]
    return tool.arm_result(CASE, draft, ["[TEST] 가을 체험학습 안내"], True, False, CALLS, doors)


def test_tone_metrics_counts_endings_greeting_and_closing():
    facts = tool.tone_metrics("안녕하세요, 보호자님.\n준비물은 도시락이랍니다. 9시까지 와 주세요! 궁금한 점은 언제든 알려 주세요 :)")
    assert facts["greeting"] is True and facts["closing"] is True
    assert facts["endings"]["랍니다"] == 1
    assert facts["endings"]["해요체"] == 2
    assert facts["emoticons"] == 1
    plain = tool.tone_metrics("등원은 9시까지입니다.")
    assert plain["endings"] == {"합니다체": 1}
    assert plain["greeting"] is False and plain["closing"] is False
    assert tool.tone_metrics("")["characters"] == 0


def test_result_shape_and_checks():
    arms = {"with_memory": arm("안녕하세요. 도시락과 물통이에요." + "가" * 300, 3),
            "without_memory": arm("도시락과 물통이에요.", 0)}
    row = tool.compare_case(CASE, arms)
    assert row["errors"] == [] and row["grounding_kept"] is True and row["same_evidence_documents"] is True
    for name in tool.ARMS:
        assert len(row[name]["excerpt"]) <= tool.EXCERPT
        assert set(row[name]) >= {"excerpt", "metrics", "facts_kept", "evidence_documents", "calls"}
    assert row["with_memory"]["metrics"]["characters"] > tool.EXCERPT
    wrong = tool.compare_case(CASE, {"with_memory": arm("도시락", 0), "without_memory": arm("", 3)})
    assert wrong["grounding_kept"] is False
    assert {"with_memory:memories_not_delivered", "without_memory:memories_leaked",
            "without_memory:no_draft", "grounding_lost"} <= set(wrong["errors"])
    no_calls = tool.arm_result(CASE, "도시락과 물통이에요.", [], None, False,
                               {"total": 0, "by_role": {}}, [])
    assert "model_not_called" in no_calls["errors"]


def test_door_without_about_fails_offline_and_is_reported(monkeypatch):
    called = []

    class Offline:
        def json(self, system, user):
            called.append(user)
            return json.loads(tool.fake_reply("DOCUMENT", user))

    doors = []
    monkeypatch.setattr(Door, "json", tool.observe_doors(Door.json, doors))
    user = json.dumps({"question": CASE["body"], "chunks": [], "memories": []})
    with pytest.raises(ValueError, match="About"):
        Door("답 쓰기", None, model=Offline()).json("system", user)
    assert called == []
    result = tool.arm_result(CASE, None, [], None, True, CALLS, doors)
    assert "about_missing" in result["errors"]
    Door("답 쓰기", About(), model=Offline()).json("system", user)
    assert len(called) == 1 and doors[-1] == {"site": "답 쓰기", "about_set": True, "memories": 0}


def test_live_without_key_stops_before_db(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        tool.main(["--live", "--out", str(tmp_path / "live.json")])
    assert not list(tmp_path.iterdir())


def test_estimate_stays_under_cap(capsys):
    assert tool.main(["--estimate", "--max-calls", "20"]) == 0
    facts = json.loads(capsys.readouterr().out)
    assert facts["expected_calls"] == 20 and facts["max_usd"] < 0.1
    with pytest.raises(SystemExit):
        tool.main(["--estimate", "--max-calls", "0"])
