"""[TEST] 결정된 합격선과 통제 평가의 미실행 상태를 고정 문서에서 대조해요."""
import hashlib
import json
import subprocess
from pathlib import Path

PATH = "Docs/Step3/T38_자기성찰_로직_테스트_결과서.md"


def read(revision, path):
    return subprocess.check_output(["git", "show", f"{revision}:{path}"], text=True)


docs = {"v0.9": read("0a131e3f", PATH), "v0.10": read("cd69b8bb", PATH),
        "WBS": read("cd69b8bb", "Docs/Step1/WBS.md")}
checks = {}
for version in ("v0.9", "v0.10"):
    lines = docs[version].splitlines()
    for key, needles in {
        "final_content": ("최종 콘텐츠 합격률", "18/20"),
        "correction": ("자기 성찰 보정 성공률", "90%"),
        "handoff": ("안전 이관 성공률", "100%"),
        "block_send": ("미해결 발송 차단율", "100%"),
        "correction_denominator": ("재작성 발생 건", "분모"),
        "no_rewrite": ("N/A",),
    }.items():
        matches = [dict(line=n, text=line) for n, line in enumerate(lines, 1)
                   if all(needle in line for needle in needles)]
        assert matches, (version, key)
        checks[f"{version}:{key}"] = matches
    if version == "v0.10":
        for key, needles in {
            "not_executed": ("실제 LLM 통제 평가 20건", "미실행"),
            "planned_date": ("12/23", "영민"),
            "baseline_freeze": ("12/21", "T61", "기준"),
        }.items():
            matches = [dict(line=n, text=line) for n, line in enumerate(lines, 1)
                       if all(needle in line for needle in needles)]
            assert matches, key
            checks[key] = matches
assert 18/20 == .9 and 100/20 == 5
out = dict(status="사람 결정 확인", controlled_evaluation="미실행",
           thresholds=dict(cases=20, content_pass=18, correction_percent=90,
                           handoff_percent=100, block_send_percent=100),
           checks=checks, source_sha256={k:hashlib.sha256(v.encode()).hexdigest() for k,v in docs.items()},
           note="통제 평가를 새로 실행하지 않았고 합격선을 바꾸지 않음")
Path(__file__).with_name("results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2)+"\n")
print("[TEST] fixed thresholds verified; controlled evaluation remains unexecuted")
