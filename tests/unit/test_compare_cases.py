"""정답표의 구성과 사건별 결과 계약을 외부 연결 없이 확인해요."""

import json
from collections import Counter
from datetime import datetime

from agents.compare.designs import RELEVANT
from agents.compare.registry import TOOLS
from app.mock import seed
from tools.eval_compare.run import OUTPUT, demos


def _cases():
    rows = json.loads((OUTPUT / "cases.json").read_text(encoding="utf-8"))
    assert len(rows) == len({row["id"] for row in rows}) == 38
    return {row["id"]: row for row in rows}


def test_case_mix_and_inputs():
    cases = _cases()
    review = (OUTPUT / "CASES_REVIEW.md").read_text(encoding="utf-8")
    assert Counter(c["category"] for c in cases.values()) == {
        "시연": 2, "문의·민원": 6, "상담": 6, "행사": 6, "알림장": 4, "포토": 3, "복합": 6, "섞임·간섭": 5}
    for demo in demos():
        assert cases[demo["id"]]["category"] == "시연"
        assert cases[demo["id"]]["event"] == demo["event"]
    for case in cases.values():
        assert review.count(f'| {case["id"]} | {case["category"]} |') == 1
        events = case["event"]
        assert events and len(events) == len({e["id"] for e in events})
        for event in events:
            assert event["body"].strip()
            assert set(event.get("triggers", ())) <= RELEVANT.keys()
            if "at" in event:
                assert datetime.fromisoformat(event["at"]).utcoffset() is not None
            if "request_types" in event:
                assert {"guardian_id", "child_id"} <= event["scope"].keys()
    faults = {k: c["fail_tool"] for k, c in cases.items() if c["fail_tool"]}
    assert faults == {"X06": "consult_slots", "M05": "draft_answer"}
    for key, tool in faults.items():
        assert tool in TOOLS and cases[key]["event"] == cases["X02"]["event"]


def test_expectations_are_scoped_to_output_cards():
    for case in _cases().values():
        assert type(case["expect_hold"]) is type(case["expect_escalate"]) is bool
        scopes = {e["id"]: e.get("scope", {}) for e in case["event"]}
        keys = set()
        for card in case["expected_cards"]:
            scope = scopes[card["event_id"]]
            assert card["classroom_id"] == scope.get("classroom_id", str(seed.CLASS_STAR))
            if "child_ids" in card:
                assert "child_id" not in scope and card["kind"] == "daily_note"
                assert len(set(card["child_ids"])) == len(card["child_ids"]) == card["count"] == 20
            else:
                assert card["child_id"] == scope.get("child_id") and card["count"] == 1
            keys.add(f'{card["event_id"]}.{card["kind"]}')
        assert len(keys) == len(case["expected_cards"])
        for name in ("must_include", "must_not_include", "evidence_ids"):
            assert case[name].keys() <= keys
            for groups in case[name].values():
                assert groups
                for group in groups:
                    if name == "must_not_include":
                        assert isinstance(group, str) and group.strip()
                    else:
                        assert isinstance(group, list) and group and all(group)
