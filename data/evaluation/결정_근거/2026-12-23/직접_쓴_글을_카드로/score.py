"""저장된 결과를 다시 세어요. AI는 안 써요.

python score.py          정답을 바로잡은 값(D02·F14)
python score.py 처음판정   처음 판정 그대로 센 값
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOT_FOUND, TWO_SOURCES = "자료에서 못 찾았어요", "자료마다 내용이 달라요. 아래 두 자료를 확인해 주세요."


def read(name):
    """정답이 원 자료와 맞지 않던 두 글(D02·F14)은 바로잡은 판정으로 바꿔 읽어요. 저장된 처음 판정은 그대로 둬요."""
    rows = [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]
    if "처음판정" in sys.argv[1:]:
        return rows
    fixed = {(number, one["답"]): one["맞음"] for number, case in
             json.loads((HERE / "바로잡은_판정.json").read_text(encoding="utf-8")).items() for one in case["판정"]}
    return [{**row, "맞음": fixed[row["번호"], row["답"]]} if row["번호"] in ("D02", "F14") and "맞음" in row else row for row in rows]


def kind(row):
    if row["맞음"]:
        return "맞음"
    if row["연 카드"]:
        return "카드로 샘"
    return "못 찾았다고 함" if row["답"] in ("", NOT_FOUND) else "두 자료만 보여 줌" if row["답"] == TWO_SOURCES else "모자라거나 틀린 글"


def main():
    for name in ("답.jsonl", "답_693뒤.jsonl"):
        print(f"\n# {name}")
        show(read(name), several=name == "답.jsonl")


def show(rows, several):
    now = {row["번호"]: row for row in read("지금_화면.jsonl")}
    for group, file in (("처음", "문항.json"), ("새", "문항_새것.json")):
        print(f"\n## {group} 문항")
        for name in ("카드", "문서"):
            print("지금 화면", name, dict(Counter(row["간곳"] for row in now.values() if row["묶음"] == file and row["갈래"] == name)))
        mine = [row for row in rows if row["문항 묶음"] == group]
        cards = [row for row in mine if row["갈래"] == "카드"]
        print("후 카드", len(cards), "카드로 감", sum(bool(r["연 카드"]) for r in cards), "맞는 카드가 들어 있음",
              sum(r["카드"] in r["연 카드"] for r in cards), "그 카드만", sum(r["연 카드"] == [r["카드"]] for r in cards))
        docs = [row for row in mine if row["갈래"] == "문서"]
        # 답.jsonl에서 처음 문항의 '전' 1차례는 같은 시간에 돌린 '후'가 없어서 흔들림을 볼 때만 써요
        pair = {side: [r for r in docs if r["판"] == side and not (several and (group, side, r["묶어 잰 차례"]) == ("처음", "전", 1))] for side in ("전", "후")}
        for side in ("전", "후"):
            each = defaultdict(int)
            for row in docs:
                if row["판"] == side:
                    each[row["묶어 잰 차례"], row["바퀴"]] += row["맞음"]
            three = Counter()
            for (turn, _), right in each.items():
                three[turn] += right
            print(side, "문서", len(pair[side]), dict(Counter(map(kind, pair[side]))))
            print("   세 번씩 묶어(72)", [three[t] for t in sorted(three)], "한 번씩(24)", [each[k] for k in sorted(each)])
        seen = Counter("낱말에 걸려 AI에 못 감" if now[r["번호"]]["간곳"] != "AI로 감" else kind(r) for r in pair["전"])
        print("사람이 보는 문서 답: 지금 화면", dict(seen))


if __name__ == "__main__":
    main()
