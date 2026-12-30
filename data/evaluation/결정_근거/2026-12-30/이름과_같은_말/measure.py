"""[TEST] 이름과 글자가 같은 보통 낱말이 알림장 초안과 문의 답에 그대로 남는지 실제 AI로 재요. DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 3 > raw/after.jsonl   (옛 판도 같은 파일로 재요)
채점: python measure.py score raw/before.jsonl raw/after.jsonl
"""
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
AT_ONCE = 3  # 같은 AI를 쓰는 다른 시험을 막지 않게 세 개씩만 불러요


def run(job):
    case, turn, spec = job
    calls, start, day = [], time.monotonic(), date.fromisoformat(spec["today"])

    class Outside:
        """바깥으로 나가는 글과 돌아온 답을 그대로 남겨요. 이름 가리기는 이 앞에서 끝나요."""

        def __init__(self, role):
            self.role, self.model = role, None

        def json(self, system, user):
            row = dict(role=self.role, sent=user[-3000:])
            calls.append(row)
            try:
                self.model = self.model or OpenAIModel(self.role)
                row["answer"] = self.model.json(system, user)
                return row["answer"]
            except Exception as error:
                row["error"] = type(error).__name__
                raise

    if "memo" in case:
        child = dict(child_id="own", display_name=spec["child"], memo=f"{spec['child']}이가 {case['memo']}" if not case["memo"].startswith("하늘이 ") else case["memo"], requests=[])
        note, = draft_daily_notes(dict(input_id="t", note_date=spec["today"], classroom=dict(name="햇님반", age_group=5), activities="자유 놀이를 했어요.",
                                       supplies="", menu=None, children=[child], roster_names=[spec["child"], *spec["names"]]),
                                  writer=Door("알림장 쓰기", model=Outside("DOCUMENT")), checker=Door("알림장 검사", model=Outside("CHECKER")), workers=1)
        text = "\n".join(line["value"] for line in note["content"]["items"] if line["key"] == "child")
        result = dict(text=text, checks=[(c["kind"], c["problem"]) for c in note["open_checks"]])
    else:
        about = About(tuple(spec["names"]), (spec["child"], "햇님반"))
        got = writing.write_answer(case["q"], [dict(chunk_id=1, document_id="d1", document_title="12월 가정통신문", content=case["chunk"], score=1.0)],
                                   Door("답 쓰기", about, model=Outside("DOCUMENT")), Door("답 검사", about, model=Outside("CHECKER")), today=day, reply_card=True,
                                   who=dict(role="학부모(이 요청을 낸 보호자)", today=day, child=spec["child"], classroom="햇님반", age_group=5))
        text = writing.card_text(got)
        result = dict(text=text, checks=got["check_result"]["issues"])
    ok = bool(text) and all(w in text for w in case["has"]) and not any(w in text for w in case["never"])
    names = [n for n in spec["names"] if any(re.search(rf"(?<![가-힣]){n}(?:이?(?:가|는|를|랑|와|과|에게|한테|야)|은|을)?(?![가-힣])", c["sent"]) for c in calls)]
    return dict(id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), ok=None if any("error" in c for c in calls) else ok,
                named=[w for w in case["never"] if w != "친구" and w in text], leaked=names, **result, calls=calls)


def score(*paths):
    cases, per = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text())["cases"]}, []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        good, right = Counter((cases[r["id"]]["group"], r["ok"]) for r in rows), defaultdict(list)
        print(f"== {path}")
        for group in dict.fromkeys(c["group"] for c in cases.values()):
            print(f"{group}: {good[group, True]}/{good[group, True] + good[group, False]} · 답 못 받음 {good[group, None]}")
        print("없던 친구가 생김:", sum("친구" in cases[r["id"]]["never"] and "친구" in r["text"] for r in rows),
              "· 다른 아이 이름이 확인 없이 남음:", sum(bool(r["named"]) and not r["checks"] for r in rows), "· 이름이 밖으로 나감:", sum(bool(r["leaked"]) for r in rows),
              "· 선생님 확인이 붙음:", dict(Counter(cases[r["id"]]["group"] for r in rows if r["checks"])), "· 가운데", sorted(r["seconds"] for r in rows)[len(rows) // 2], "초")
        for r in rows:
            if r["ok"] is not None:
                right[r["id"]].append(r["ok"])
            if r["ok"] is False:
                print("  틀림", r["id"], r["turn"], r["text"], sep=" | ")
        per.append(right)
    if len(per) == 2:
        old, new = per
        print("원래 다 맞다가 절반 넘게 틀린 문항:", [i for i in old if new.get(i) and all(old[i]) and sum(new[i]) * 2 < len(new[i])])


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요
    from agents.ask import About, Door
    from agents.graphs import answer as writing
    from agents.graphs.daily_note import draft_daily_notes
    from agents.llm import OpenAIModel
    from app.core import ai_runs

    ai_runs.record = lambda **_: None
    spec, ids = json.loads((HERE / "cases.json").read_text()), sys.argv[2:]
    jobs = [(c, t, spec) for t in range(1, int(sys.argv[1]) + 1) for c in spec["cases"] if not ids or c["id"] in ids]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(run, jobs):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
