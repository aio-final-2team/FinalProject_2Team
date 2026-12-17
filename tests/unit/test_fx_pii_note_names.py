"""[TEST] 최초 호출, 자료 재조회와 재작성에서 다른 아이 이름이 되살아나지 않아요."""

from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

from agents.graphs.daily_note import draft_daily_notes
from app.modules.daily_notes import runner
from tests.unit.test_note_gather import Model, Toolbox


def test_other_names_stay_local_through_gather_review_and_rewrite(monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "1")
    memo = "[TEST] 가온이와 나래가 내일 블록 놀이, note@example.org"
    child = dict(child_id="kid", display_name="가온", memo=memo, care_notes=[{"content": "나래와 그림"}])
    payload = dict(note_date="2026-12-17", activities="12월 18일 나래와 블록 놀이",
                   children=[child], roster_names=["가온", "나래"])
    original = deepcopy(payload)
    toolbox = Toolbox([{"title": "나래와 블록", "content": "나래가 탑을 쌓음"}])
    gather = Model({"calls": [{"tool": "child_photos"}]}, {"calls": []})
    writer = Model({"child": "가온이와 나래가 탑을 쌓았어요."})
    checker = Model({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "나래가 있었나요?"}]},
                    {"checks": []})

    [note] = draft_daily_notes(payload, writer, checker, workers=1, toolbox_for=lambda _: toolbox, gather_model=gather)
    assert gather.calls == writer.calls == checker.calls == 2
    assert "나래" not in str(gather.users + writer.users + checker.users)
    assert gather.users[0]["teacher_memo"] == "[TEST] 가온이와 ○○가 내일 블록 놀이, [이메일]"
    assert writer.users[1]["review_issues"][0]["problem"] == "○○가 있었나요?"
    assert checker.users[0]["draft"][0]["value"] == "가온이와 ○○가 탑을 쌓았어요."
    assert "나래" not in str(note["content"]) and "가온이와" in str(note["content"])
    assert "나래" not in str(note["open_checks"] + note["trace"])
    assert [check["kind"] for check in note["open_checks"]] == ["other_child"]
    assert payload == original


def test_parallel_notes_keep_only_each_own_name():
    memo = "[TEST] 가온이와 나래가 하늘색 블록을 쌓았어요."
    children = [dict(child_id=name, display_name=name, memo=memo) for name in ("가온", "나래")]
    payload = dict(note_date="2026-12-17", activities="블록 놀이", children=children,
                   roster_names=["가온", "나래", "하늘"])
    writer = Model({"child": memo})
    checker = Model({"checks": [{"kind": "sensitive", "problem": memo}]})

    notes = draft_daily_notes(payload, writer, checker, workers=2)
    expected = {"가온": "[TEST] 가온이와 ○○가 하늘색 블록을 쌓았어요.",
                "나래": "[TEST] ○○이와 나래가 하늘색 블록을 쌓았어요."}
    assert {data["child_name"]: data["child_memo"] for data in writer.users} == expected
    assert {data["child_memo"] for data in checker.users} == set(expected.values())
    for note in notes:
        masked = expected[note["child_id"]]
        assert note["content"]["items"][-1]["value"] == masked
        assert next(c for c in note["open_checks"] if c["kind"] == "sensitive")["problem"] == masked


def test_runner_stub_masks_result_and_preserves_check_and_source(monkeypatch):
    monkeypatch.setattr(runner, "settings", replace(
        runner.settings, daily_note_writer="app.modules.daily_notes.stub_writer:write"))
    child = dict(child_id=str(uuid4()), display_name="가온", memo="[TEST] 가온이와 나래가 놀았어요.", requests=[])
    payload = dict(note_date="2026-12-17", activities="블록 놀이", supplies="", children=[child],
                   roster_names=["가온", "나래"], menu=dict(document_id="나래", title="식단표", text="밥"))
    [note] = runner._write(payload, "run", toolbox_for=None)
    assert any(check["kind"] == "other_child" for check in note["open_checks"])
    assert "나래" not in str(note["open_checks"])
    items = {item["key"]: item for item in note["content"]["items"]}
    assert items["child"]["value"] == "[TEST] 가온이와 ○○가 놀았어요."
    assert items["meal"]["source"]["document_id"] == "나래"
    assert child["memo"] == "[TEST] 가온이와 나래가 놀았어요."
