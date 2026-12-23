"""전후 차이가 우연으로 나올 만한지 저장된 답만으로 세요. AI는 안 써요. python 우연.py

문항 안에서 전·후 이름표를 섞어 다시 세요. 두 판이 같다면 이만한 차이가 얼마나 자주 나오는지예요.
"""
import json
import random
from collections import defaultdict
from pathlib import Path

HERE, TIMES = Path(__file__).parent, 10000
NOT_FOUND = "자료에서 못 찾았어요"
COUNTS = {"맞음": lambda r: r["맞음"], NOT_FOUND: lambda r: not r["맞음"] and r["답"] in ("", NOT_FOUND)}


def rows(name):
    found = [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]
    # 같은 시간에 돌린 '후'가 없는 차례는 빼요(score.py와 같아요).
    return [r for r in found if r["갈래"] == "문서" and not (
        name == "답.jsonl" and (r["문항 묶음"], r["판"], r["묶어 잰 차례"]) == ("처음", "전", 1))]


def chance(data, count):
    asked = defaultdict(lambda: {"전": [], "후": []})
    for r in data:
        asked[r["문항 묶음"], r["번호"]][r["판"]].append(int(count(r)))
    before, after = (sum(sum(v[side]) for v in asked.values()) for side in ("전", "후"))
    draw, hits = random.Random(23), 0
    for _ in range(TIMES):
        moved = 0
        for v in asked.values():
            pool = v["전"] + v["후"]
            draw.shuffle(pool)
            moved += sum(pool[len(v["전"]):]) - sum(pool[:len(v["전"])])
        hits += abs(moved) >= abs(after - before)
    return before, after, hits / TIMES


for title, name in (("432번씩", "답.jsonl"), ("#693이 들어온 뒤 144번씩", "답_693뒤.jsonl")):
    for label, count in COUNTS.items():
        before, after, p = chance(rows(name), count)
        print(f"{title} · {label}: {before} → {after}, 같은 판이어도 이만큼 벌어질 확률 {p:.3f}")
