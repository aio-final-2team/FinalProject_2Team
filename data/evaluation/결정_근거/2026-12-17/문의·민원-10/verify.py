"""[TEST] 대기 한도·재전달 원본의 구성과 저장 결과를 다시 확인해요."""
import hashlib
import json
from collections import Counter
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parent
    payload = json.loads((folder / "results.json").read_text())
    assert payload["commit"].startswith("ad2958df")
    cases = payload["cases"]
    assert len(cases) == 540 and len(payload["sweep_cases"]) == 90
    assert Counter((r["repeat"], r["limit"], r["group"]) for r in cases) == {
        (rep, limit, group): 30 for rep in (1, 2, 3) for limit in (90, 180, 300)
        for group in ("delay", "failure")}
    summary = []
    for rep in (1, 2, 3):
        for limit in (90, 180, 300):
            for group in ("delay", "failure"):
                rows = [r for r in cases if (r["repeat"], r["limit"], r["group"]) == (rep, limit, group)]
                assert [r["duration"] for r in rows] == (
                    payload["delay_seconds"] if group == "delay" else payload["failure_seconds"])
                for row in rows:
                    cards = row["snapshot"]["cards"]
                    assert len(cards) == 1 and cards[0]["kind"] == "reply_draft"
                    assert row["has_draft"] == bool(cards[0]["draft"].get("text"))
                    assert not row["missing"] and row["snapshot"]["status"] == "awaiting_review"
                    if row["reason"]:
                        assert not row["has_draft"] and cards[0]["check_result"]["passed"] is False
                    assert row["observed_wait"] == min(row["duration"], row["limit"])
                summary.append(dict(repeat=rep, limit=limit, group=group, cases=len(rows),
                                    completed=sum(r["has_draft"] for r in rows),
                                    unnecessary_handoff=sum(r["unnecessary_handoff"] for r in rows),
                                    missing=sum(r["missing"] for r in rows),
                                    extra_cards=sum(max(0, len(r["snapshot"]["cards"]) - 1) for r in rows),
                                    reasons=dict(Counter(r["reason"] or "completed" for r in rows))))
    assert summary == payload["summary"]
    for row in payload["sweep_cases"]:
        assert row["publications"] == 1
        assert row["requeues"] == [0, 0, 1, 1, 1, 1]
        assert row["card_counts"] == [0, 0, 0, 0, 1, 1]
        assert [t["elapsed"] for t in row["timeline"]] == [299.999, 300, 300.001, 600, 600.001, 900]
        last = row["timeline"][-1]["snapshot"]
        assert last["cards"][0]["draft"] == {}
        handoffs = [e for e in last["events"] if e["detail"].get("handoff_reason") == "card_missing"]
        assert len(handoffs) == 1
    result = dict(commit=payload["commit"], timeout_cases=len(cases), queue_loss_cases=len(payload["sweep_cases"]),
                  summary=summary, external_model_calls=payload["external_model_calls"],
                  source_sha256={name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                                 for name in ("measure.py", "results.json", "run.log")})
    (folder / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("[TEST] verified 540 timeout cases and 90 queue-loss cases")


if __name__ == "__main__":
    main()
