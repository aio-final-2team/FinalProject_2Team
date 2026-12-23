"""저장된 결과를 다시 세어요: python score.py"""
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent


def rows(name):
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]


groups, sent = defaultdict(list), defaultdict(Counter)
for row in rows("문의별.jsonl"):
    groups[row["묶음"], row["판"]].append(row)
    for place, kinds in row["AI로_나간_개인정보"].items():
        for kind in kinds:
            sent[row["묶음"], place, kind][row["판"]] += 1
for (group, version), items in groups.items():
    line = (f"{group} · {version}: {len(items)}번 중 빈 카드 {sum(r['빈_카드'] for r in items)}"
            f", 권한 밖 안내 {sum(r['권한_밖_안내'] for r in items)}")
    if "판정_틀림" in items[0]:
        line += (f", 틀림 판정 AI {sum(bool(r['판정_틀림']) for r in items)}"
                 f" · 다시 읽음 {sum(bool(r['다시_읽은_판정_틀림']) for r in items)}")
    print(line + f", 답 시간 가운데 값 {median(r['초'] for r in items):.1f}초, AI 호출 {sum(len(r['AI_호출']) for r in items)}"
          f", 새 길을 탄 답 {sum(r['빈_조회를_받고_자료_찾기'] for r in items)}")
print("\n문항마다 빈 카드")
blank = defaultdict(Counter)
for (group, version), items in groups.items():
    for row in items:
        blank[group, row["문항"]][version] += row["빈_카드"]
for (group, case), count in sorted(blank.items()):
    if sum(count.values()):
        print(f"{group} · {case}: 전 {count['전']} → 후 {count['후']}")
print("\n바깥 AI로 나간 개인정보(나간 답의 수)")
for (group, place, kind), count in sorted(sent.items()):
    print(f"{group} · {place} AI · {kind}: 전 {count['전']} → 후 {count['후']}")
print("\n알림장")
notes = defaultdict(list)
for row in rows("알림장별.jsonl"):
    notes[row["판"]].append(row)
for version, items in notes.items():
    print(f"{version}: {len(items)}번 중 틀림 판정 AI {sum(r['판정_틀림'] for r in items)} · 다시 읽음 {sum(r['다시_읽은_판정_틀림'] for r in items)}"
          f", 담임에게 확인이 뜬 글 {sum(bool(r['담임에게_뜬_확인']) for r in items)}"
          f", 돌봄 메모 내용이 나온 글 {sum('견과' in r['알림장'] or '알레르기' in r['알림장'] or '책' in r['알림장'] for r in items)}")
