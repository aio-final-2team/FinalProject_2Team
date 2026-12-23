"""가상 기억 평가의 입력 경계와 분모를 모델 호출 없이 검증한다."""

import json

import pytest

from tools import eval_memory as ev


def cases():
    return json.loads(ev.CASES.read_text(encoding="utf-8"))["cases"]


def test_retrieval_across_all_cases_without_models(monkeypatch):
    monkeypatch.setattr(ev.OpenAIModel, "json", lambda *args: pytest.fail("기본 평가가 모델을 호출함"))
    original = ev.store.state()
    rows = ev.evaluate(cases())
    assert {row["id"] for row in rows} == {f"M{i:02}" for i in range(1, 9)}
    assert all(row["passed"] for row in rows), [row for row in rows if not row["passed"]]
    # 확인한 돌봄 메모는 어느 사례에서도 글 쓰는 AI의 입력에 없어요.
    assert not any(care["content"] in str(row["inputs"]) for case, row in zip(cases(), rows) for care in case.get("care", []))
    assert ev.store.state() is original


def test_temporary_request_reworded_and_leaked_preference(monkeypatch):
    case = cases()[0]
    case["question"] = "이번 상담에 한해 16:00에 뵙고 싶습니다."
    assert ev.evaluate([case])[0]["passed"]
    del case["must_include"]["preferences"]
    case["must_exclude"]["preferences"] = ["다른 보호자의 요청"]
    load = ev.memories.load_preferences

    def leak(*args):
        return load(*args) + [{"content": "다른 보호자의 요청", "structured": {}}]

    monkeypatch.setattr(ev.memories, "load_preferences", leak)
    row = ev.evaluate([case])[0]
    assert not row["passed"] and row["leaks"]["preferences"] == ["다른 보호자의 요청"]


def test_mock_drafts_and_judgments_only_for_retrieval_passes(monkeypatch, tmp_path):
    data = cases()
    data[0]["must_include"]["preferences"] = []
    rows = ev.evaluate(data)
    judged = []

    def fake_json(self, system, user):
        payload = json.loads(user)
        if system == ev.JUDGE:
            judged.append(payload["case"]["id"])
            if judged[-1] == "M02":
                return {"outdated": "false"}
            return dict(wrong_family=False, habit_as_today=judged[-1] == "M05", outdated=False, ignored=False)
        if "draft" in payload:
            return dict(passed=True, issues=[], checks=[], memo_has_other=True)
        if "chunks" in payload:
            quote = payload["chunks"][0]["content"]
            return dict(text=quote, evidence=[dict(chunk_id=1, quote=quote)])
        return {"child": payload["child_memo"]}

    monkeypatch.setattr(ev.OpenAIModel, "json", fake_json)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    out = tmp_path / "drafts.json"
    assert not ev.score_writing(data, rows, out)
    report = json.loads(out.read_text(encoding="utf-8"))
    assert judged == [c["id"] for c in data[1:]]
    assert (report["eligible"], report["passed"], report["failed"]) == (7, 5, 1)
    assert report["counts"] == dict(wrong_family=0, habit_as_today=1, outdated=0, ignored=0)
    assert "draft" not in report["results"][0]
    assert report["results"][1]["draft"] == data[1]["notice"]
    assert data[4]["memo"] in report["results"][4]["draft"]
