"""문항.csv와 가상 원 식단표를 다시 맞춰 결과.csv를 만들어요. AI는 부르지 않아요.

저장소 맨 위에서: PYTHONPATH=apps/api:. python "data/evaluation/결정_근거/2026-12-23/식단_알레르기_확인/재현.py"
"""

import csv
import re
from datetime import date, timedelta
from pathlib import Path

from app.modules.daily_notes.menu_allergy import day_meals, matches

HERE, DAY = Path(__file__).parent, date(2026, 12, 23)
MENUS = Path("data/fixtures/kg-demo-01/menu")
# 가상 원 식단표는 글에서 번호·이름을 바로 찾은 것을 정답으로 삼아요(제품 코드의 표를 쓰지 않아요).
FIXTURE = {"달걀": "①|달걀|계란", "우유": "②|우유|치즈|요구르트", "밀": "⑥|통밀", "대두": "⑤|두부|두유|콩나물",
           "새우": "⑨|새우", "땅콩": "⑬|땅콩", "호두": "⑭|호두", "견과류": "⑬|⑭|땅콩|호두"}

rows = []
for q in csv.DictReader((HERE / "문항.csv").open(encoding="utf-8")):
    body = f"| 날짜 | 점심 |\n| --- | --- |\n| 12-23(수) | {q['식단']} |\n{q['번호 풀이']}"
    found = matches([q["알레르기 메모"]], day_meals(body, DAY))
    rows.append([q["묶음"], q["알레르기 메모"], q["식단"], q["떠야 하나"], found])
for path in sorted(MENUS.glob("MN-2026-W*.md")) + sorted(MENUS.glob("MN-2027-W*.md")):
    if "PREVIEW" in path.name:
        continue
    text = path.read_text(encoding="utf-8")
    for n in range(80):
        day = date(2026, 11, 2) + timedelta(n)
        line = next((x for x in text.splitlines() if x.startswith(f"| {day:%m-%d}(")), None)
        if line:
            for item, words in FIXTURE.items():
                rows.append(["가상 원 식단표", f"{item} 알레르기가 있어요.", line.strip("| "), "예" if re.search(words, line) else "아니요",
                             matches([f"{item} 알레르기가 있어요."], day_meals(text, day))])
with (HERE / "결과.csv").open("w", encoding="utf-8", newline="") as out:
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["묶음", "알레르기 메모", "식단", "떠야 하나", "떴나", "맞음", "걸린 음식"])
    for *head, want, found in rows:
        got = "예" if found else "아니요"
        writer.writerow([*head, want, got, "O" if got == want else "X",
                         " / ".join(f"{meal} {dish}: {'·'.join(names)}" for meal, dish, names in found)])
for group in dict.fromkeys(row[0] for row in rows):
    part = [row for row in rows if row[0] == group]
    print(group, "| 떠야 함", sum(r[3] == "예" for r in part), "놓침", sum(r[3] == "예" and not r[4] for r in part),
          "| 안 떠야 함", sum(r[3] != "예" for r in part), "잘못 뜸", sum(r[3] != "예" and bool(r[4]) for r in part))
