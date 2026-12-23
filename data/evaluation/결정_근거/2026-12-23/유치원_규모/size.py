"""유치원알리미 2026년 2차 공시(일반 현황)에서 원 하나의 학급 수와 원아 수 분포를 세요. 실행: python3 size.py <공시 CSV>"""
import csv, json, sys
from statistics import mean, median

rows = []
for r in csv.reader(open(sys.argv[1], encoding="utf-8-sig")):
    if r[0] == "교육청명" or len(r) < 29:
        continue
    v = r[-18:]                                 # 홈페이지 칸에 쉼표가 있는 줄이 있어 뒤에서부터 세요
    n = [int(x or 0) for x in v[:16]]
    rows.append((r[3], sum(n[:5]), sum(n[11:16])))   # 설립유형, 학급 수, 원아 수(특수 포함)
def pct(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(len(v) * p))]
out = {}
for name, pick in {"전체": lambda t: True, "사립": lambda t: t.startswith("사립"), "국공립": lambda t: not t.startswith("사립")}.items():
    g = [x for x in rows if pick(x[0])]
    run = [x for x in g if x[2] > 0]            # 원아가 한 명이라도 있는 원
    k, c = [x[2] for x in run], [x[1] for x in run]
    out[name] = {"공시 원 수": len(g), "원아가 있는 원 수": len(run), "원아 합": sum(k), "원아 평균": round(mean(k), 1), "원아 중앙값": median(k), "원아 90번째 백분위": pct(k, .9), "원아 99번째 백분위": pct(k, .99),
                 "학급 평균": round(mean(c), 1), "학급 중앙값": median(c), "학급 90번째 백분위": pct(c, .9), "학급 99번째 백분위": pct(c, .99), "학급당 원아": round(sum(k) / sum(c), 1)}
print(json.dumps(out, ensure_ascii=False, indent=1))
