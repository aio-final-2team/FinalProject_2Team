"""[TEST] 보존한 60건 원본을 다시 집계해요. 서비스나 모델을 다시 실행하지 않아요."""
import hashlib
import json
from collections import Counter
from pathlib import Path


def main():
    folder = Path(__file__).resolve().parent
    payload = json.loads((folder / "results.json").read_text())
    assert payload["commit"] == "ad2958df"
    rows = payload["cases"]
    assert len(rows) == 60
    assert Counter(r["mode"] for r in rows) == {"partial": 20, "missing": 20, "conflict": 20}
    summary = {mode: {key: sum(r[key] for r in rows if r["mode"] == mode)
                      for key in ("matched", "marked", "empty", "h3")}
               for mode in ("partial", "missing", "conflict")}
    assert summary == payload["summary"]
    for row in rows:
        if row["mode"] == "partial":
            assert row["matched"] and row["marked"] and not row["h3"] and row["status"] == "done"
            assert row["quotes"] == ["준비물은 물통"] and "물통" in row["draft"]
            assert "확인하지 못했어요" in row["draft"]
        else:
            assert row["empty"] and row["h3"] and row["status"] == "held" and row["draft"] == ""
    result = dict(commit=payload["commit"], verification="saved_raw_evidence_only", rows=len(rows), summary=summary,
                  source_sha256={name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                                 for name in ("measure.py", "results.json")}, external_model_calls=0)
    (folder / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", result)


if __name__ == "__main__":
    main()
