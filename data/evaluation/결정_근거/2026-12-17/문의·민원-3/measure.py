"""[TEST] 정해 둔 자료 순서와 모델 응답으로 수집 한도를 비교해요. 외부 호출은 없어요."""
import json
import statistics
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch

from agents.graphs import gather as module
from agents.llm import ModelError


class Model:
    def __init__(self, case):
        self.case, self.count = case, 0

    def json(self, system, user):
        self.count += 1
        return dict(calls=[dict(tool="documents", args={"query": f"차례{self.count} 자료{slot}"})
                           for slot in range(4)])


class Box:
    def __init__(self, case):
        self.case, self.calls, self.returned = case, 0, []

    def specs(self):
        return [dict(name="documents", description="[TEST] 가상 자료", args={})]

    def call(self, name, args):
        self.calls += 1
        turn, slot = map(int, (args["query"].split()[0][2:], args["query"].split()[1][2:]))
        result = []
        for rank in range(4):
            gold = (turn, slot, rank) == (self.case["target_round"], self.case["slot"], self.case["rank"])
            result.append(dict(chunk_id=9999 if gold else turn * 100 + slot * 10 + rank,
                               document_title="[TEST] 준비물", content="[TEST] 준비물은 물통이에요." if gold else
                               "[TEST] 다른 날짜 안내예요. " + "활동 기록 " * 30,
                               location="본문", effective_from="2026-12-17", score=0.9 - rank * 0.1))
        self.returned.extend(result)
        return result


def main():
    fixtures = [dict(case=i, target_round=i % 5 + 1, slot=i % 4, rank=(i // 5) % 4) for i in range(40)]
    results = []
    for limit in (1, 3, 5):
        for repeat in (1, 2):
            for case in fixtures:
                model, box, trace = Model(case), Box(case), []
                started = time.perf_counter()
                with patch.object(module, "MAX_ROUNDS", limit):
                    found = module.gather("[TEST] 12월 17일 준비물은 무엇인가요?", box, model,
                                          today=date(2026, 12, 17), trace=trace)
                elapsed = time.perf_counter() - started
                assert model.count == limit and box.calls == limit * 4 and len(found) <= 12
                with patch.object(module, "MAX_CANDIDATES", 1000):
                    uncapped = module.pick_candidates([box.returned])
                results.append(dict(**case, round_limit=limit, repeat=repeat, model_stub_calls=model.count,
                                    tool_calls=box.calls, picked=len(found), seconds=elapsed,
                                    fetched=any(x["chunk_id"] == 9999 for x in box.returned),
                                    hit=any(x["chunk_id"] == 9999 for x in found),
                                    hit_without_final_cap=any(x["chunk_id"] == 9999 for x in uncapped)))
    summaries = []
    for limit in (1, 3, 5):
        for repeat in (1, 2):
            group = [r for r in results if r["round_limit"] == limit and r["repeat"] == repeat]
            summaries.append(dict(round_limit=limit, repeat=repeat, cases=len(group),
                                  fetched=sum(r["fetched"] for r in group), hits=sum(r["hit"] for r in group),
                                  cut_after_fetch=sum(r["fetched"] and not r["hit"] for r in group),
                                  tool_calls=sum(r["tool_calls"] for r in group),
                                  model_stub_calls=sum(r["model_stub_calls"] for r in group),
                                  median_seconds=statistics.median(r["seconds"] for r in group)))
    class RepeatModel:
        def json(self, system, user):
            return dict(calls=[dict(tool="documents", args={"query": f"차례1 자료{s}"}) for s in range(5)])
    box, trace = Box(fixtures[0]), []
    module.gather("[TEST] 중복", box, RepeatModel(), today=date(2026, 12, 17), trace=trace)
    assert box.calls == 4 and trace.count("gather:repeat:documents") == 8
    class Failed:
        def json(self, *args):
            raise ModelError("[TEST] 실패")
    assert module.gather("[TEST] 실패", Box(fixtures[0]), Failed(), today=date(2026, 12, 17)) is None
    output = dict(commit="ad2958df", strength="측정(가상 분포)", external_model_calls=0, fixtures=fixtures,
                  summary=summaries, invariants=dict(duplicate_tool_calls=box.calls, skipped_duplicates=8,
                                                   model_failure_returns_none=True), cases=results)
    Path(__file__).with_name("results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", summaries)


if __name__ == "__main__":
    main()
