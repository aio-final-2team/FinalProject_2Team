"""알림장별.jsonl을 판마다 세요. 이 폴더에서 `python score.py`."""

import json
from pathlib import Path

ROWS = [json.loads(line) for line in (Path(__file__).parent / "알림장별.jsonl").read_text(encoding="utf-8").splitlines()]
for name in ("고치기 전", "고친 뒤"):
    rows = [r for r in ROWS if r["판"] == name]
    print(name, len(rows), {
        "메모가 AI에 나간 글": sum(r["메모가_AI에_나감"] for r in rows),
        "메모 내용이 나온 알림장": sum(any(w in r["알림장"] for w in ("견과", "알레르기", "책")) for r in rows),
        "틀린 글(다시 읽음)": sum(r["다시_읽은_판정_틀림"] for r in rows),
        "틀린 글(판정 AI)": sum(r["판정_틀림"] for r in rows),
        "담임에게 확인할 것이 뜬 글": sum(bool(r["담임에게_뜬_확인"]) for r in rows),
        "N4를 지난 일로 단정": sum(r["지난_일로_단정"] for r in rows)})
