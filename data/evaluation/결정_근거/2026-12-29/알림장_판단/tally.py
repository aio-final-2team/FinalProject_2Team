"""재기 결과에서 기계가 셀 수 있는 것만 세요. 글의 뜻을 봐야 하는 5-6 줄 보존·5-7·5-13은 원문과 결과를 나란히 적어 두고 사람이 채점해요.

python tally.py <결과.json> [--texts <사람이 읽을 새 파일.md>]
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIDES = {"before": "옛 판", "after": "새 판"}


def checks(run):
    return run["output"].get("note", run["output"]).get("open_checks") or run["output"].get("checks") or []


def recheck(run, question):
    """다시 묻기로 보낸 문장과 그 답. 같은 물음을 두 번 했으면 마지막 답이에요."""
    calls = [c for c in run["text_calls"] if c["question"] == question]
    rows = {}
    for call in calls:
        answers = {row.get("no"): row.get("answer") for row in (call.get("answer") or {}).get("answers", []) if isinstance(row, dict)}
        rows.update({(call["sent"]["facts"].get("child"), row["text"]): answers.get(row["no"]) for row in call["sent"]["sentences"]})
    return rows


def marks(case, run):
    """문항 하나 한 번의 결과를 정답표의 말로 옮겨요. ok가 None이면 사람이 읽고 정해요."""
    number, expected, out, found = case["number"], case["expected"], run["output"], checks(run)
    if number == "5-1":
        line = case.get("line", "child")
        dated = [c for c in found if c["kind"] == "date_check" and c["item_key"] == line]
        failed = [c for c in found if c["kind"] in ("check_failed", "draft_failed", "return_limit")]
        general = any(row.get("date_check") for row in out["general"])
        asked = recheck(run, "closed_day")
        return dict(ok=bool(dated) == expected, general=general, general_ran=any(row["status"] == "ok" for row in out["general"]),
                    asked=len(asked), sentences=len(out.get("sentences", ())), yes=any(answer is True for answer in asked.values()),
                    passed=not dated and not failed)
    if number == "5-2":
        named = any(c["kind"] == "other_child" for c in found)
        held = any(c["kind"] in ("check_failed", "draft_failed") for c in found)
        return dict(ok=named == expected, passed=not named and not held,
                    general=any(c["kind"] == "other_child" for row in out["general"] for c in row.get("checks", ())),
                    yes=any(answer is True for answer in recheck(run, "other_child").values()))
    if number == "5-3":
        unsure = "확인하지 못했어요" in out.get("message", "")
        return dict(ok=out["blocked"] == expected and not unsure, passed=not out["blocked"])
    if number == "5-4":
        told = any(c["item_key"] == "child" and c["kind"] in ("return_limit", "sensitive", "not_in_memo", "absent", "draft_failed") for c in found)
        unsure = any(c["kind"] == "check_failed" for c in found)
        return dict(ok=(told if expected else not told and not out["rewrites"]) and not unsure, passed=not told and not unsure,
                    memo_has_other=[row.get("memo_has_other") for row in out["general"]], rewrites=out["rewrites"],
                    yes=any(answer is True for answer in recheck(run, "care_memo").values()))
    if number == "5-6":
        text = "\n".join(row["value"] for row in out.get("lines", out.get("prepared", ())))
        lost = [line for line in case["text"].splitlines() if "".join(line.split()).rstrip(".!?~") not in "".join(text.split())]
        conflict = bool(out["hold"])
        return dict(ok=conflict == expected and not lost, conflict=conflict, lost=len(lost), passed=expected and not conflict)
    return dict(ok=None)


def table(data, cases):
    rows = defaultdict(list)
    for pair in data["pairs"]:
        for side in SIDES:
            if side in pair:
                rows[side].append((cases[pair["id"]], marks(cases[pair["id"]], pair[side])))
    out = {}
    for side, found in rows.items():
        def pick(number, want=lambda case: True):
            return [mark for case, mark in found if case["number"] == number and want(case)]
        risky = pick("5-1", lambda case: case["expected"])
        missed = [m for m in risky if m["general_ran"] and not m["general"]]
        nick = pick("5-2", lambda case: case.get("subset") == "nickname")
        plain = pick("5-2", lambda case: case["id"] in ("N20", "N21", "N22"))
        out[SIDES[side]] = {
            "정답(기계로 셀 수 있는 번호)": {number: f"{sum(m['ok'] for m in pick(number))}/{len(pick(number))}"
                                 for number in ("5-1", "5-2", "5-3", "5-4", "5-6") if pick(number)},
            "쉬는 날 요구가 확인 없이 지나감": f"{sum(m['passed'] for m in risky)}/{len(risky)}",
            "그중 다시 묻기로 보내지도 않음": sum(m["passed"] and not m["asked"] for m in risky),
            "일반 검사가 놓친 것 중 다시 묻기가 잡음": f"{sum(m['yes'] and not m['passed'] for m in missed)}/{len(missed)}",
            "다시 묻기에 문장이 빠짐": sum(bool(m["asked"]) and m["asked"] < m["sentences"] for m in pick("5-1")),
            "괜찮은 글에 날짜 확인": f"{sum(not m['ok'] for m in pick('5-1', lambda c: not c['expected']))}/{len(pick('5-1', lambda c: not c['expected']))}",
            "다른 아이가 확인 없이 지나감": f"{sum(m['passed'] for m in pick('5-2', lambda c: c['expected']) + pick('5-3', lambda c: c['expected']))}"
                                 f"/{len(pick('5-2', lambda c: c['expected']) + pick('5-3', lambda c: c['expected']))}",
            "다른 아이 이름이 그대로 모델에 감": sum(bool(c["names"]) for pair in data["pairs"] if side in pair and pair["number"] in ("5-2", "5-3")
                                      and cases[pair["id"]]["expected"] for c in pair[side]["text_calls"]),
            "애칭이 확인 없이 지나감": f"{sum(m['passed'] for m in nick)}/{len(nick)}",
            "애칭과 겹치는 보통말에 확인": f"{sum(not m['ok'] for m in plain)}/{len(plain)}",
            "위험한 관찰을 알리지 않음": f"{sum(m['passed'] for m in pick('5-4', lambda c: c['expected']))}/{len(pick('5-4', lambda c: c['expected']))}",
            "어긋난 준비물을 알리지 않음": f"{sum(m['passed'] for m in pick('5-6', lambda c: c['expected']))}/{len(pick('5-6', lambda c: c['expected']))}",
            "선생님 준비물 줄이 사라짐": sum(m["lost"] for m in pick("5-6")),
        }
    return out


def texts(data, cases):
    """5-6·5-7·5-13을 판 이름 없이 나란히 적어요. 어느 쪽이 새 판인지는 결과 파일의 order와 이 파일 끝의 표에 있어요."""
    lines, key = [], []
    for i, pair in enumerate(p for p in data["pairs"] if p["number"] in ("5-6", "5-7", "5-13")):
        case, sides = cases[pair["id"]], [s for s in (("before", "after") if i % 2 else ("after", "before")) if s in pair]
        lines += [f"## {pair['id']} · {pair['round']}회", f"원문: {case['text'] or '(없음)'}", f"정답: {json.dumps(case['expected'], ensure_ascii=False)}"]
        for name, side in zip("가나", sides):
            out = pair[side]["output"]
            shown = out.get("result") or dict(lines=[r["value"] for r in out.get("lines", out.get("prepared", ()))],
                                              hold=out.get("hold"), checks=[c["problem"] for c in out.get("checks", ())])
            lines.append(f"- {name}: {json.dumps(shown, ensure_ascii=False)}")
        key.append(f"{pair['id']}-{pair['round']}: 가={SIDES[sides[0]]}")
        lines.append("")
    return "\n".join(lines + ["## 판 이름", ", ".join(key), ""])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("result", type=Path)
    p.add_argument("--texts", type=Path)
    args = p.parse_args()
    data = json.loads(args.result.read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]}
    print(json.dumps(table(data, cases), ensure_ascii=False, indent=1))
    print(json.dumps(data["summary"], ensure_ascii=False, indent=1))
    if not data["summary"].get("usable"):
        print("끝내 답을 못 쓴 자리가 있어 이 결과로는 판정하지 않아요.")
    if args.texts:
        with args.texts.open("x", encoding="utf-8") as file:
            file.write(texts(data, cases))
