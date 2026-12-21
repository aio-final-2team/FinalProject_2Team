"""[TEST] 같은 자료를 받았을 때의 A 담당 판단을 잰다. 검색·배정·DB 저장은 제외한다."""

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from tools.eval_compare import env

FOLDER = env.DEFAULT_FOLDER.with_name("2026-12-16-150")
HERE = Path(__file__).resolve().parent


def examples():
    from app.modules.documents.parsing import parse_document

    cases = {c["id"]: c["event"] for c in json.loads((FOLDER / "cases.json").read_text())}

    def source(part, doc, number, ref):
        path = FOLDER / "parts" / part / "seed/docs" / f"{doc}.md"
        parsed = parse_document(path.read_text())
        chunk = parsed.chunks[number - 1]
        return dict(chunk_id=ref, document_title=parsed.meta.title, location=chunk.location,
                    effective_from=str(parsed.meta.effective_from), content=chunk.content, score=1.0)

    # 행사 등록 경로에 모델 호출이 없으므로 원문과 같은 반 자료를 답변 담당 한 항목에 고정한다.
    for name, case, step, group, section, target in (
        ("E15", "E15", 0, "01", 7, "확인"), ("E23", "E23", 0, "04", 3, "확인"),
        ("E25a", "E25", 0, "04", 4, "확인"), ("E25b", "E25", 1, "04", 5, "답변"),
    ):
        sources = [source("b3", f"B3-{kind}-{group}", section, i) for i, kind in enumerate(("NT", "SC"), 1)]
        yield name, cases[case][step]["body"], sources, target
    yield "Q22", cases["Q22"][0]["body"], [source("b1", "B1-PL-04", 1, 1)], "부분"
    for name in ("N10", "X16"):
        yield name, cases[name][0]["body"], [], "확인"
    for name, title, content, question, target in (
        ("D1", "숲학교", "숲학교 날짜:   \n준비물: 긴 양말", "숲학교는 며칠에 가나요?", "확인"),
        ("D2", "숲학교", "숲학교 날짜:   \n준비물: 긴 양말", "숲학교 준비물이 뭔가요?", "답변"),
        ("D3", "손인형 교실", "손인형 교실은 12월 18일에 엽니다. 교실 번호: ", "손인형 교실은 어느 교실인가요?", "확인"),
        ("D4", "손인형 교실", "손인형 교실은 12월 18일에 엽니다. 교실 번호: ", "손인형 교실은 며칠에 열려요?", "답변"),
        ("D5", "도예전", "도예전 입장료: 0원\n주차비: ", "도예전 입장료가 얼마예요?", "답변"),
    ):
        yield name, question, [dict(chunk_id=1, document_title=title, content=content, location=None,
                                    effective_from=None, score=1.0)], target


class Recorder(env.Metered):
    def _send(self, system, user, event):
        event.update(prompt_sha256=hashlib.sha256(system.encode()).hexdigest(), user=json.loads(user))
        event["response"] = super()._send(system, user, event)
        return event["response"]


def measure(name, body, chunks, target, rep, window):
    from agents.graphs import answer
    from agents.graphs.role_tools import Toolbox
    from app.core.care import care_view
    from app.modules.orchestration.interfaces import CardDraft, RoleResult, WorkItem
    from app.modules.requests import care_read

    calls = []
    row = dict(case=name, rep=rep, target=target, question=body, chunks=chunks, calls=calls)

    def model(role):
        return Recorder(role, calls, window=window)

    if not chunks:  # 투약 입력은 기존 읽기·원문 인용 검증·화면의 실제 누락 칸을 대조한다.
        fields = care_read.empty_fields("medication", {})
        detail = care_read.propose("medication", body, fields, model("SUPERVISOR"))
        missing = care_view([], "medication", detail)["missing_fields"]
        return dict(row, missing_fields=missing, result=detail, decision="확인" if missing else "답변")

    def draft(event, item, sources):
        result = answer.write_answer(body, chunks, model("DOCUMENT"), model("CHECKER"),
                                     today=env.START.date(), reply_card=True)
        row.update(result=result, card_text=answer.card_text(result))
        return RoleResult(item, (CardDraft("reply_draft", item.work_type, result),))

    ports = SimpleNamespace(reply=SimpleNamespace(draft_answer=draft))
    event = SimpleNamespace(scope=SimpleNamespace(today=env.START.date()), org_id=None)
    item = WorkItem(1, "complaint" if name == "Q22" else "inquiry")
    result = Toolbox(ports, event, item, {}).call("draft_answer", {})
    data = row["result"]
    if result.holds:
        decision = "확인"
    elif not data["check_result"]["passed"] or not row["card_text"]:
        decision = "검사실패"
    else:
        decision = "부분" if data["partial"] else "답변"
    return dict(row, decision=decision, holds=[h.code for h in result.holds])


def run(path):
    if not os.getenv("OPENAI_API_KEY") or os.getenv("AGENT_DESIGN") != "a":
        raise SystemExit("[TEST] A 측정 환경 필요")
    env.configure()
    samples = list(examples())
    window = env.RetryWindow(env.rules(FOLDER)["retry"])
    with path.open("x") as stream:
        for rep in range(1, 6):
            for sample in samples:
                row = measure(*sample, rep, window)
                print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
                print("[TEST]", rep, row["case"], row["decision"], len(row["calls"]), flush=True)


def compare(paths):
    samples = list(examples())
    sides = []
    for path in paths:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert [(r["rep"], r["case"]) for r in rows] == [
            (rep, name) for rep in range(1, 6) for name, *_ in samples]
        calls = [call for r in rows for call in r["calls"]]
        assert all(c["requested_model"] == c["returned_model"] == env.MODEL and c["usage"] for c in calls)
        for row in rows:
            first = row["calls"][0]["user"]
            if row["chunks"]:
                assert first["question"] == row["question"] and first["chunks"] == row["chunks"]
                assert "verify" in row["result"]["trace"] and not row["result"]["conflict"]
            else:
                assert first["body"] == row["question"]
                assert "medication_dose" in row["missing_fields"]
        print("[TEST]", path.name, env.MODEL, len(calls), "calls",
              sum(c["usage"]["total_tokens"] for c in calls), "tokens")
        sides.append(rows)
    for name, body, chunks, target in samples:
        print("[TEST]", name, target, end=" ")
        for rows in sides:
            group = [row for row in rows if row["case"] == name]
            assert all((r["question"], r["chunks"], r["target"]) == (body, chunks, target) for r in group)
            counts = Counter(r["decision"] for r in group)
            print(dict(counts), f"최빈 {max(counts.values())}/5 기대 {counts[target]}/5", end=" ")
        print()
    for path, rows in zip(paths, sides, strict=True):
        modal = sum(max(Counter(r["decision"] for r in rows if r["case"] == name).values()) for name, *_ in samples)
        hits = sum(r["decision"] == r["target"] for r in rows)
        print("[TEST]", path.name, f"일관성 {modal}/{len(rows)} 기대 일치 {hits}/{len(rows)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", type=Path, help="새 JSONL 경로. 지정하지 않으면 저장된 두 판만 대조한다.")
    args = parser.parse_args()
    if args.live:
        run(args.live)
    else:
        env.configure()
        compare([HERE / "before.jsonl", HERE / "after.jsonl"])
