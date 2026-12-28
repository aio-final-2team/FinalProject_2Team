"""[TEST] 확인 카드 칸·취소 문장 8문항 × N회. 계획(look·send)은 첫_질문_알아듣기/measure.py의 채점을 그대로 쓰고, 칸 값만 더 본다.
사용: python measure.py <저장소 루트> 3 4 [문항 파일] [결과 앞이름]   (OPENAI_API_KEY·LLM_MODEL_SUPERVISOR는 환경에서, 결과는 이 폴더)
정답 칸이 목록이면 그 안의 값이면 같음. 양이 다른 수이거나 오는 분이 정답 밖의 사람이면 '틀린 값'(선생님이 받는 값이 달라요).
"""
import hashlib, json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for line in (HERE / "questions.sha256").read_text().splitlines():
    digest, name = line.split()
    assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest, f"{name}가 고정 뒤 바뀌었어요"
BASE = HERE.parent / "첫_질문_알아듣기"
QFILE = sys.argv[4] if len(sys.argv) > 4 else "questions.json"
TAG = sys.argv[5] + "_" if len(sys.argv) > 5 else "" if QFILE == "questions.json" else QFILE.split("_")[0] + "_"
sys.argv = [str(BASE / "measure.py"), sys.argv[1], sys.argv[2], sys.argv[3], "999", str(HERE / QFILE)]
sys.path.insert(0, str(BASE))
import measure as m  # noqa: E402  (첫 판 채점·기록 그대로)
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

rows = list(ThreadPoolExecutor(int(sys.argv[3])).map(m.one, [(q, r) for r in range(1, int(sys.argv[2]) + 1) for q in m.Q]))
cells = invented = right = wrong = 0
num = lambda v: re.sub(r"\D", "", v or "")
misses = []
for row in rows:
    q = m.Qd[row["id"]]
    want, got = q["expect"]["care"], (row["plan"]["send"] or {}).get("care") or {}
    if want is None:
        continue
    for key, value in want.items():
        ok, have = (value if isinstance(value, list) else [value]), got.get(key) or None
        cells += 1
        right += have in ok
        if have not in ok:
            bad = bool(have) and (num(have) != num(ok[0]) if key == "medication_dose" and ok[0] else key.startswith("pickup_"))
            wrong += bad
            misses.append([row["id"], row["run"], key, ok, have, "틀린 값" if bad else "다른 말"])
    invented += sum(1 for k, v in got.items() if v and v.replace(" ", "") not in q["q"].replace(" ", ""))
res = {"plan": m.summary(rows, "새 판"), "care_cells": cells, "care_right": right, "care_invented": invented, "care_wrong": wrong, "care_misses": misses,
       "wrong_send": [(r["id"], r["run"], (r["plan"]["send"] or {}).get("type")) for r in rows
                      if r["grade"]["send_miss"] or r["grade"]["send_wrong_type"] or r["grade"]["send_extra"]],
       "wrong_look": [(r["id"], r["run"]) for r in rows if r["grade"]["what"] is False or r["grade"]["range"] is False]}
(HERE / f"{TAG}plans.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
(HERE / f"{TAG}summary.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
print(json.dumps(res, ensure_ascii=False))
