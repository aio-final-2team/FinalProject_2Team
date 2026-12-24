"""답별.jsonl을 재기·묶음·판마다 세요. 판정은 판 이름을 가리고 글을 읽어 적은 값이에요."""
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

rows = [json.loads(line) for line in (Path(__file__).parent / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
groups: dict[tuple, list] = defaultdict(list)
times: dict[tuple, list] = defaultdict(list)
for row in rows:
    groups[(row["재기"], row["묶음"], row["판"])].append(row)
    if "판정" in row:
        times[(row["재기"], row["판"])].append(row)
for (measure, group, arm), items in sorted(groups.items()):
    if "판정" in items[0]:
        counts = dict(Counter(row["판정"] for row in items).most_common())
        print(f"[TEST] {measure}번째 재기 · {group} · {arm}: {counts} / {len(items)},",
              "앞 질문에 다시 답함", sum(row["앞_질문에_다시_답함"] for row in items))
    else:
        print(f"[TEST] {measure}번째 재기 · {group} · {arm}: 민감한 앞글이 AI에 감",
              sum(row["민감한_앞글이_AI에_감"] for row in items), "/", len(items))
for (measure, arm), items in sorted(times.items()):
    print(f"[TEST] {measure}번째 재기 · {arm}: 가운데 시간 {median(row['초'] for row in items)}초,",
          f"AI 호출 {sum(row['AI_호출'] for row in items) / len(items):.1f}번")
