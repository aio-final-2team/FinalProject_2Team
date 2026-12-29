"""[TEST] 최초 호출, 자료 재조회와 재작성에서 다른 아이 이름이 되살아나지 않아요."""

import json
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

from agents.graphs.daily_note import draft_daily_notes
from app.modules.daily_notes import runner
from tests.unit.test_note_gather import Model, Toolbox


class Checker(Model):
    """일반 검사 답은 차례로, 다시 묻는 문장은 모두 다른 아이 이야기라고 답해요."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.asked = []

    def json(self, system, user):
        data = json.loads(user)
        if "sentences" not in data:
            return super().json(system, user)
        self.asked.append(data)
        return {"answers": [{"no": row["no"], "answer": True} for row in data["sentences"]]}


def test_other_names_stay_local_through_gather_review_and_rewrite(monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "1")
    memo = "[TEST] 가온이와 나래가 내일 블록 놀이, note@example.org"
    child = dict(child_id="kid", display_name="가온", memo=memo)
    payload = dict(note_date="2026-12-17", activities="12월 18일 나래와 블록 놀이",
                   children=[child], roster_names=["가온", "나래"])
    original = deepcopy(payload)
    toolbox = Toolbox([{"title": "나래와 블록", "content": "나래가 탑을 쌓음"}])
    gather = Model({"calls": [{"tool": "child_photos"}]}, {"calls": []})
    writer = Model({"child": "가온이와 나래가 탑을 쌓았어요."})
    checker = Checker({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "나래가 있었나요?"}]},
                      {"checks": []})

    [note] = draft_daily_notes(payload, writer, checker, workers=1, toolbox_for=lambda _: toolbox, gather_model=gather)
    assert gather.calls == writer.calls == checker.calls == 2
    assert "나래" not in str(gather.users + writer.users + checker.users + checker.asked)
    assert [row["text"] for data in checker.asked for row in data["sentences"]] == [
        "가온이와 [가림1]가 탑을 쌓았어요.", "[TEST] 가온이와 [가림1]가 내일 블록 놀이, [이메일]"]
    token = gather.users[0]["teacher_memo"].split("와 ", 1)[1].split("가 내일", 1)[0]
    assert token.startswith("⟪") and token.endswith("⟫")
    assert gather.users[0]["teacher_memo"] == f"[TEST] 가온이와 {token}가 내일 블록 놀이, [이메일]"
    assert writer.users[1]["review_issues"][0]["problem"] == f"{token}가 있었나요?"
    assert checker.users[0]["draft"][0]["value"] == f"가온이와 {token}가 탑을 쌓았어요."
    assert note["content"]["items"][-1]["value"] == "가온이와 나래가 탑을 쌓았어요."
    assert "나래" in str(note["open_checks"])
    assert "⟪" not in str(note) and "○○" not in str(note)
    assert [check["kind"] for check in note["open_checks"]] == ["other_child"]
    assert payload == original


def test_parallel_notes_keep_only_each_own_name():
    memo = "[TEST] 가온이와 나래가 하늘색 블록을 쌓았어요."
    children = [dict(child_id=name, display_name=name, memo=memo) for name in ("가온", "나래")]
    payload = dict(note_date="2026-12-17", activities="블록 놀이", children=children,
                   roster_names=["가온", "나래", "하늘"])
    writer = Model({"child": memo})
    checker = Checker({"checks": [{"kind": "sensitive", "problem": memo}]})

    notes = draft_daily_notes(payload, writer, checker, workers=2)
    for data in writer.users + checker.users:
        visible = [name for name in ("가온", "나래") if name in data["child_memo"]]
        assert len(visible) == 1
        own, = visible
        if "child_name" in data:
            assert data["child_name"] == own
        other = "나래" if own == "가온" else "가온"
        assert other not in str(data) and "하늘색" in data["child_memo"]
        assert own in data["child_memo"] and "⟪" in data["child_memo"]
        token = (data["child_memo"].removeprefix("[TEST] 가온이와 ").split("가 하늘색", 1)[0]
                 if own == "가온" else data["child_memo"].removeprefix("[TEST] ").split("이와 나래", 1)[0])
        assert token.startswith("⟪") and token.endswith("⟫")
        assert data["child_memo"] == memo.replace(other, token)
    assert len(writer.users) == len(checker.users) == len(checker.asked) == 2
    for data in checker.asked:
        own, other = ("가온", "나래") if data["facts"]["child"] == "가온" else ("나래", "가온")
        assert own in str(data["sentences"]) and other not in str(data["sentences"])
    assert {data["child_name"] for data in writer.users} == {"가온", "나래"}
    assert all(any(name in data["child_memo"] for data in checker.users) for name in ("가온", "나래"))
    assert {data["child_memo"] for data in writer.users} == {data["child_memo"] for data in checker.users}
    for note in notes:
        assert note["content"]["items"][-1]["value"] == memo
        assert next(c for c in note["open_checks"] if c["kind"] == "sensitive")["problem"] == memo
        assert "⟪" not in str(note) and "○○" not in str(note)


def test_runner_stub_preserves_local_result_check_and_source(monkeypatch):
    monkeypatch.setattr(runner, "settings", replace(
        runner.settings, daily_note_writer="app.modules.daily_notes.stub_writer:write"))
    child = dict(child_id=str(uuid4()), display_name="가온", memo="[TEST] 가온이와 나래가 놀았어요.", requests=[])
    payload = dict(note_date="2026-12-17", activities="블록 놀이", supplies="", children=[child],
                   roster_names=["가온", "나래"], menu=dict(day="2026-12-17", document_id="나래", title="식단표", text="밥"))
    [note] = runner._write(payload, "run", toolbox_for=None)
    assert any(check["kind"] == "other_child" for check in note["open_checks"])
    assert "나래" in str(note["open_checks"])
    items = {item["key"]: item for item in note["content"]["items"]}
    assert items["child"]["value"] == "[TEST] 가온이와 나래가 놀았어요."
    assert "⟪" not in str(note) and "○○" not in str(note)
    assert items["meal"]["source"]["document_id"] == "나래"
    assert child["memo"] == "[TEST] 가온이와 나래가 놀았어요."
