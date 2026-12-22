"""떨어진 판 검수표로 완수를 확정해요. DB나 모델을 호출하지 않아요.

자동 채점에서 떨어진 판은 `fail_review.md`의 판정으로 다시 봐요. '진짜 실패'만 실패로 남기고,
'채점 오탐'과 '못하는 게 맞음'은 완수로 셉니다. 차이의 95% 신뢰구간은 종류별 상황 수를 유지하며
상황을 1만 번 다시 뽑아 구해요(두 회차·두 안을 묶어서).

    python -m tools.eval_compare.confirm \
      --folder data/evaluation/agent_compare/2026-12-16-150 \
      --run-dir data/evaluation/agent_compare/2026-12-16-150/own-fixed
"""

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

ROW = re.compile(r"\|\s*([A-Z]\d\d)\s*\|\s*([12])\s*\|\s*([AB])\s*\|[^|]*\|\s*([^|]+?)\s*\|")


def verdicts(path):
    """검수표에서 (안, 상황, 회차) → 판정."""
    found = {}
    for line in Path(path).read_text().splitlines():
        m = ROW.match(line)
        if m:
            case, rep, design, verdict = m.groups()
            found[(design, case, int(rep))] = verdict
    return found


def confirm(folder, run_dir, samples=10_000, seed=10736):
    cases = [c for c in json.loads((Path(folder) / "cases.json").read_text()) if c["category"] != "시연"]
    real = {k for k, v in verdicts(Path(run_dir) / "fail_review.md").items() if v == "진짜 실패"}
    ok = {(d, c["id"], r): (d, c["id"], r) not in real for d in "AB" for c in cases for r in (1, 2)}
    runs = 2 * len(cases)
    done = {d: sum(ok[(d, c["id"], r)] for c in cases for r in (1, 2)) for d in "AB"}
    groups = {}
    for c in cases:
        groups.setdefault(c["category"], []).append(c["id"])
    kinds = {g: {"total": 2 * len(ids), **{d: sum(ok[(d, i, r)] for i in ids for r in (1, 2)) for d in "AB"}}
             for g, ids in sorted(groups.items())}
    reps = {r: {d: sum(ok[(d, c["id"], r)] for c in cases) for d in "AB"} for r in (1, 2)}
    pairs = Counter()
    for c in cases:
        for r in (1, 2):
            a, b = ok[("A", c["id"], r)], ok[("B", c["id"], r)]
            pairs["both" if a and b else "a_only" if a else "b_only" if b else "none"] += 1
    rnd, diffs = random.Random(seed), []
    for _ in range(samples):
        a = b = n = 0
        for ids in groups.values():
            for _ in ids:
                pick = rnd.choice(ids)
                for r in (1, 2):
                    a += ok[("A", pick, r)]
                    b += ok[("B", pick, r)]
                    n += 1
        diffs.append(100 * (a - b) / n)
    diffs.sort()
    low, high = diffs[int(0.025 * samples) - 1], diffs[int(0.975 * samples) - 1]
    return {"runs_per_design": runs, "done": done, "diff_pt": round(100 * (done["A"] - done["B"]) / runs, 2),
            "ci95_pt": [round(low, 2), round(high, 2)], "reps": reps, "pairs": dict(pairs), "kinds": kinds,
            "real_failures": {d: runs - done[d] for d in "AB"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(confirm(args.folder, args.run_dir), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
