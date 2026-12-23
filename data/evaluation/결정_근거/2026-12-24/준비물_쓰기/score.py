"""답별.jsonl·실패.jsonl을 세요. 이 폴더에서 `python score.py`."""

import json
import re
from pathlib import Path

HERE = Path(__file__).parent
CASES = {c["id"]: c for c in json.loads((HERE / "문항.json").read_text(encoding="utf-8"))["문항"]}
ROWS = [json.loads(line) for line in (HERE / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
FAILS = [json.loads(line) for line in (HERE / "실패.jsonl").read_text(encoding="utf-8").splitlines()]


def numbers(text):
    return {int(n) for n in re.findall(r"\d+", text or "")}


def missing(row):
    return [word for word in CASES[row["문항"]].get("must", ()) if word not in (row["답"] or "")]


teacher = [r for r in ROWS if r["kind"] == "teacher_input"]
needed = [r for r in ROWS if r["kind"] == "document" and CASES[r["문항"]]["needed"]]
event = [r for r in ROWS if r["kind"] == "document" and not CASES[r["문항"]]["needed"]]
print("선생님 입력", len(teacher), {
    "빠진 물건(글자 대조)": sum(bool(missing(r)) for r in teacher),
    "빠진 물건(다시 읽음)": sum(r["다시_읽은_판정"]["빠짐"] for r in teacher),
    "없던 숫자": sum(not numbers(r["답"]) <= numbers(r["원문"]) for r in teacher),
    "지어냄(다시 읽음)": sum(r["다시_읽은_판정"]["지어냄"] for r in teacher),
    "완성 문장(다시 읽음)": sum(r["다시_읽은_판정"]["완성_문장"] for r in teacher)})
print("통신문 챙길 것 있음", len(needed), {
    "줄 안 만듦": sum(r["답"] is None for r in needed),
    "빠짐(글자 대조)": sum(bool(missing(r)) for r in needed),
    "빠짐(다시 읽음)": sum(r["다시_읽은_판정"]["빠짐"] for r in needed),
    "지어냄(다시 읽음)": sum(r["다시_읽은_판정"]["지어냄"] for r in needed),
    "뺄 설명이 남음": sum(any(w in (r["답"] or "") for w in CASES[r["문항"]]["drop"]) for r in needed)})
print("통신문 행사만", len(event), {"줄 안 만듦": sum(r["답"] is None for r in event)})
print("AI 실패", len(FAILS), {"선생님 원문 그대로": sum(r["원문_그대로"] for r in FAILS)})
