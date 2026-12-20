"""격리한 0037 템플릿에서 실제 접수·감독·저장·채점 연결을 확인한다."""

import json
import os
import subprocess
import sys

import pytest

from tools.eval_compare import env, real, score


def test_real_requires_explicit_design(monkeypatch):
    monkeypatch.delenv("AGENT_DESIGN", raising=False)
    with pytest.raises(ValueError):
        real.designs("real", "A")
    monkeypatch.setenv("AGENT_DESIGN", "legacy")
    assert real.designs("real", "A") == {"A": real}
    assert real.designs("real", "B") == {"B": real}
    monkeypatch.setenv("AGENT_DESIGN", "a")
    with pytest.raises(ValueError):
        real.designs("real", "B")
    with pytest.raises(ValueError):
        real.designs("real", "AB")
    assert real.designs("real", "A") == {"A": real}


def _offline(tmp_path, design, keys):
    container = os.getenv("YCCMP_REAL_CONTAINER", "")
    if not container.startswith(real.CONTAINER_PREFIXES):
        pytest.skip("실제 측정용 격리 DB 필요")
    folder = env.DEFAULT_FOLDER.with_name("2026-12-16-150")
    cases = score.contracts(folder)
    sample, output = tmp_path / "cases.json", tmp_path / "offline.jsonl"
    sample.write_text(json.dumps([cases[k] for k in keys]))
    settings = dict(os.environ, AGENT_DESIGN=design, ANSWER_WRITER="graph")
    for key in ("OPENAI_API_KEY", "DATABASE_URL", "TEST_DATABASE_URL", "YCCMP_EMBED_SITE"):
        settings.pop(key, None)
    slot = "B" if design == "legacy" else "A"
    subprocess.run([sys.executable, "-m", "tools.eval_compare.real", "--backend", "real", "--design", slot,
                    "--folder", str(folder), "--cases", str(sample), "--output", str(output),
                    "--offline", "--jobs", "1", "--reps", "1"], check=True, env=settings)
    return cases, list(map(json.loads, output.read_text().splitlines()))


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_offline_sources_and_grade(tmp_path, design):
    kinds = {"Q01": "reply_draft", "C01": "consult_slots", "P01": "needs_info"}
    if design == "legacy":
        del kinds["P01"]
    cases, rows = _offline(tmp_path, design, kinds)
    assert sorted(r["case_id"] for r in rows) == sorted(kinds)
    for row in rows:
        key = row["case_id"]
        step, = row["steps"]
        assert row["backend"] == "real" and row["mode"] == "offline"
        assert row["agent_design"] == design and row["totals"]["auto_messages"] == 0
        assert step["tools"] and not step["unavailable"]
        if design == "legacy":
            source, = step["sources"]
            assert not step["dispatches"] and not step["fallbacks"]
            assert source["source_kind"] == "request" and source["source_id"] in step["classifications"]
            assert source["source_id"] == step["cards"][0]["request_id"]
            assert step["tools"][0]["tool"] == ("draft_answer" if key == "Q01" else "consult_slots")
        else:
            assert step["dispatches"]
        assert kinds[key] in {c["kind"] for c in step["cards"]}
        assert row["totals"]["cards"] == len(step["cards"])
        assert not score.grade(cases[key], row)["merge"]
        assert "error" not in step and all(t["status"] == "ok" for t in step["tools"])
        if key == "Q01":
            assert row["totals"]["calls"] and step["cards"][0]["request_id"]
        if key == "C01":
            assert step["cards"][0]["draft"]["slots"]


def test_selected_photos_keep_child(tmp_path):
    cases, (row,) = _offline(tmp_path, "a", ["P05"])
    scope = cases["P05"]["event"][0]["scope"]
    step, = row["steps"]
    card, = step["cards"]
    assert len(step["sources"]) == 1 and card["child_id"] == scope["child_id"]
    assert card["draft"]["evidence_ids"] == scope["photo_ids"][1:]


@pytest.mark.parametrize(("design", "status", "expected"), [("a", "escalated", 1), ("legacy", "sent_or_booked", 1)])
def test_auto_messages_before_approval(tmp_path, design, status, expected):
    """[TEST] 사람 승인 전에 보호자 대화에 보인 에이전트 글을 접수 상태와 상관없이 세요.
    A는 권한 밖 거절 글을 붙이고 원장 보고(escalated)로 두고, legacy는 고정 안내 뒤 sent_or_booked예요."""
    _, (row,) = _offline(tmp_path, design, ["Q06"])
    step, = row["steps"]
    request, = step["classifications"].values()
    assert request["status"] == status
    assert request["auto_messages"] == step["auto_messages"] == row["totals"]["auto_messages"] == expected
