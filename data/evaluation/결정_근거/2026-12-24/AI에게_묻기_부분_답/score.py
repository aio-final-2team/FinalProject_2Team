"""답별.jsonl을 판마다 세요. 이 폴더에서 `python score.py`."""

import json
from pathlib import Path

ROWS = [json.loads(line) for line in (Path(__file__).parent / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
REST = "나머지는 자료에서 찾지 못했어요"
for name in ("고치기 전", "고친 뒤"):
    rows = [r for r in ROWS if r["판"] == name]
    half = [r for r in rows if r["갈래"] == "반쪽"]
    both, none = ([r for r in rows if r["갈래"] == kind] for kind in ("둘 다 있음", "둘 다 없음"))
    part = [r for r in half if r["찾은_부분"] != "없음"]
    print(name, {
        "찾은 부분을 틀리게 말함": f'{sum(r["찾은_부분"] == "틀림" for r in half + both)}/{len(half + both)}',
        "못 찾은 부분을 지어냄": f'{sum(r["지어냄"] for r in half + none)}/{len(half + none)}',
        "맞는 부분 답": f'{sum(r["찾은_부분"] == "맞음" and r["못_찾았다고_알림"] and not r["지어냄"] for r in half)}/{len(half)}',
        "부분 답인데 정한 문구가 없음": f'{sum(REST not in r["답"] for r in part)}/{len(part)}',
        "둘 다 답했는데 문구가 붙음": f'{sum(REST in r["답"] for r in both)}/{len(both)}'})
