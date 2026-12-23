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
    # M06의 정답은 귀가 메모도 알림장에 보내던 때 것이에요. 이제 그 한 건만 빠지고 일반 메모는 순서까지 같아야 해요.
    failed, = [row for row in rows if not row["passed"]]
    answer = next(case for case in cases() if case["id"] == "M06")["must_include"]
    assert (failed["id"], failed["leaks"]) == ("M06", {})
    assert failed["mismatches"] == dict(categories=answer["categories"], daily=answer["daily"])
    assert (failed["actual"]["categories"], failed["actual"]["daily"]) == ([], answer["daily"][1:])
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
    assert judged == [c["id"] for c in data[1:] if c["id"] != "M06"]
    assert (report["eligible"], report["passed"], report["failed"]) == (6, 4, 1)
    assert report["counts"] == dict(wrong_family=0, habit_as_today=1, outdated=0, ignored=0)
    assert "draft" not in report["results"][0]
    assert report["results"][1]["draft"] == data[1]["notice"]
    assert data[4]["memo"] in report["results"][4]["draft"]
