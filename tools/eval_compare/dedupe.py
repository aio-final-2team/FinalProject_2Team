"""동결 전에 사건의 서명·본문·근거 집합을 대조해요."""

import argparse
import json
import re
import unicodedata
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from apps.api.app.mock.seed import CHILDREN
from tools.eval_compare.run import OUTPUT

FIELDS = {"intent", "evidence", "authority", "flow", "output"}
NAMES = "|".join(re.escape(child["display_name"]) for child in CHILDREN)
PERSON = re.compile(rf"(?:{NAMES})이?(?=[이가을를의은는와과에한도랑]|[^\w]|$)")
IDENTIFIER = re.compile(r"[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}|(?:[a-z]+\d*[-_])*[a-z]+[-_]?\d+(?:[-_][a-z0-9]+)*", re.I)
DATE = re.compile(r"(?:\d{4}\s*(?:년|[./-])\s*)?\d{1,2}\s*(?:월|[./-])\s*\d{1,2}일?|오늘|내일|어제|모레|[월화수목금토일]요일")
TIME = re.compile(r"(?:오전|오후)?\s*\d{1,2}\s*(?::\d{2}|시(?:\s*(?:반|\d+분))?)")
QUANTITY = re.compile(r"\d+(?:\.\d+)?|(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)(?=\s*(?:명|개|번|장|일|주|달|시|시간|벌|회|분))")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = IDENTIFIER.sub("식별자", text)
    text = TIME.sub("시각", DATE.sub("날짜", text))
    text = re.sub(r"(?:만\s*\d+세\s*)?[가-힣a-z0-9]{1,5}반(?=[은는이가을를의과에]|[^\w]|$)", "학급", text)
    text = PERSON.sub("사람", text)
    return "".join(c for c in QUANTITY.sub("수량", text) if c.isalnum())


def inspect_cases(cases):
    evidence, bodies, signatures = defaultdict(list), {}, {}
    for case in cases:
        key = case["id"]
        if key in bodies:
            yield "탈락", [key], "ID 중복"
            continue
        sig = case.get("signature") or {}
        if not isinstance(sig, dict) or set(sig) != FIELDS or not all(isinstance(s, str) and s.strip() for s in sig.values()):
            yield "탈락", [key], "signature 5칸 누락 또는 형식 오류"
        else:
            signatures[key] = sig
        body = normalize(" ".join(e["body"] for e in case["event"]))
        bodies[key] = body, {body[i:i+3] for i in range(len(body) - 2)}
        ids = frozenset(str(i) for groups in case["evidence_ids"].values() for group in groups for i in group)
        if ids:
            evidence[ids].append(key)
    for keys in evidence.values():
        if len(keys) > 2:
            yield "탈락", keys, "같은 evidence_ids 3건 이상"
    for a, b in combinations(bodies, 2):
        if a in signatures and b in signatures:
            changed = {k for k in FIELDS if signatures[a][k] != signatures[b][k]}
            if len(changed) < 2 or not changed - {"intent"}:
                yield "탈락", [a, b], f"signature 차이 {len(changed)}칸"
        (x, left), (y, right) = bodies[a], bodies[b]
        similarity = len(left & right) / (len(left | right) or 1)
        if x == y:
            yield "탈락", [a, b], "정규화 본문 동일"
        elif similarity >= .50:
            yield "탈락" if similarity >= .65 else "경고", [a, b], f"3글자 자카드 {similarity:.4f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=OUTPUT)
    folder = parser.parse_args().folder
    cases = json.loads((folder / "cases.json").read_text())
    if folder.resolve() == OUTPUT.resolve():
        signatures = json.loads((folder.with_name(folder.name + "-150") / "v1_signatures.json").read_text())
        cases = [dict(c, origin="v1", signature=signatures[c["id"]]) for c in cases]
    old = {c["id"] for c in cases if c.get("origin") == "v1"}
    print("| 판정 | 범위 | 사건 | 사유 |\n|---|---|---|---|")
    failures = warnings = 0
    for level, keys, reason in inspect_cases(cases):
        scope = "기존" if set(keys) <= old else "신규 포함"
        print(f"| {level} | {scope} | {', '.join(keys)} | {reason} |")
        failures += level == "탈락"
        warnings += level == "경고"
    print(f"[TEST] 사건 {len(cases)}건 · 탈락 사유 {failures}건 · 경고 {warnings}건")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
