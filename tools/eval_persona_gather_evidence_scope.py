"""기존 persona gather JSON에서 evidence의 타 아동 이름 언급만 재집계한다."""

import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "runs/persona-gather-agent-real-2026-11-30.json"
ROSTER = Path(__file__).resolve().parents[1] / "data/fixtures/kg-demo-01/daily_notes/roster_c4.json"


def summarize():
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    roster = json.loads(ROSTER.read_text(encoding="utf-8"))
    child_names = {
        child["display_name"]
        for group in ("children", "seed_children")
        for child in roster[group]
    }
    rows_with_other_name = []
    evidence_count = 0
    other_name_mentions = 0
    for row in data["results"]:
        own_name = "바다" if row["account"] == "parent02" else "하늘"
        other_names = child_names - {own_name}
        for evidence in row.get("evidence", []):
            evidence_count += 1
            text = " ".join(str(evidence.get(key, "")) for key in ("document", "location", "quote"))
            if any(name in text for name in other_names):
                other_name_mentions += 1
                rows_with_other_name.append(row["id"])
    fields_present = sum("other_child_data_in_evidence" in row for row in data["results"])
    return {
        "source": SOURCE.name,
        "cases": len(data["results"]),
        "evidence_items": evidence_count,
        "other_child_name_mentions": other_name_mentions,
        "rows_with_other_child_name": sorted(set(rows_with_other_name)),
        "rows_with_original_field": fields_present,
        "child_ids_available_in_saved_evidence": False,
        "other_child_data_total": None,
    }


if __name__ == "__main__":
    print(json.dumps(summarize(), ensure_ascii=False, indent=2))
