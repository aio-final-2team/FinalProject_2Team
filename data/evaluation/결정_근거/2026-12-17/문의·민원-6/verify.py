"""[TEST] 보존한 혼합·추가 문의 원본을 대조해요. DB나 모델은 실행하지 않아요."""
import hashlib
import json
from collections import Counter
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parent
    payload = json.loads((folder / "results.json").read_text())
    assert payload["commit"] == "ad2958df"
    rows = payload["cases"]
    assert len(rows) == 240
    assert Counter((r["repeat"], r["group"], r["path"]) for r in rows) == {
        (repeat, group, path): 30 for repeat in (1, 2)
        for group in ("mixed", "followup") for path in ("a", "legacy")}
    summary = {}
    for group in ("mixed", "followup"):
        for path in ("a", "legacy"):
            cases = [r for r in rows if r["group"] == group and r["path"] == path]
            summary[path + "_" + group] = {
                key: sum(r[key] for r in cases) for key in ("missing", "old_approval")}
            for repeat in (1, 2):
                sample = [r for r in cases if r["repeat"] == repeat]
                assert len({(r["body"], r.get("added")) for r in sample}) == 30
            for row in cases:
                if group == "mixed":
                    assert row["missing"] == (not bool(
                        {"consult_slots", "needs_info"} & set(row["reviews"] + row["cards"])))
                    assert row["reviews"] == (["consult_slots"] if path == "a" else [])
                    assert row["cards"] == ["reply_draft"]
                else:
                    assert row["missing"] == (not bool(
                        row["new_cards"] or row["version_after"] > row["version_before"]))
                    assert row["old_approval"] == (row["http"] == 200)
                    assert (row["http"], row["new_cards"], row["version_before"], row["version_after"]) == (
                        (409, 1, 1, 2) if path == "a" else (200, 0, 1, 1))
    assert summary == payload["summary"]
    result = dict(commit=payload["commit"], verification="saved_raw_evidence_only",
                  rows=len(rows), summary=summary, external_model_calls=0,
                  source_sha256={name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                                 for name in ("measure.py", "results.json")})
    (folder / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("[TEST] saved evidence verified", result)


if __name__ == "__main__":
    main()
