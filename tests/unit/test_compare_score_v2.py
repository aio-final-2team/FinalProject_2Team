"""실측 없이 사건 묶음, 교체 전후의 관문과 문장 검수를 확인해요."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from tools.eval_compare import dedupe, score

V1 = score.OUTPUT
V2 = V1.with_name(V1.name + "-150")
SIG = json.loads((V2 / "v1_signatures.json").read_text())
RULES = json.loads((V2 / "rules.json").read_text())


def test_decision_gates_completion_and_rounds():
    a = dict(rate=80, critical=0, p50=85, tokens=100, missing_usage=0, untimed=0)
    b = dict(a, rate=72, p50=100)
    ci = dict(rate=[1, 10], p50=[-.2, -.1], paired_p50=[-.2, -.1])
    rounds = {1: (a, b), 2: (a, b)}
    assert score.decide_v2((a, b), rounds, [], ci) == "A 우세"
    assert score.decide_v2((a, b), rounds, [], dict(ci, rate=[0, 10])) == "구별 안 됨"
    assert score.decide_v2((a, b), rounds | {2: (b, a)}, (a, b), ci) == "구별 안 됨"
    assert score.decide_v2((a, b), rounds | {2: (b, b)}, (a, b), ci) == "구별 안 됨"
    a["critical"] = 1
    assert score.decide_v2((a, b), rounds, [], ci) == "B 우세"
    b["critical"] = 1
    assert score.decide_v2((a, b), rounds, [], ci) == "둘 다 보류"


def test_efficiency_needs_two_sets_and_no_large_loss():
    a = dict(rate=80, critical=0, p50=100, tokens=100, missing_usage=0, untimed=0)
    b = dict(a, rate=88, tokens=85)
    ci = dict(rate=[-13, 0], tokens=[.01, .2], paired_tokens=[.01, .3])
    rounds = {1: (a, b), 2: (a, b)}
    assert score.decide_v2((a, b), rounds, (a, b), ci) == "B 우세"
    assert score.decide_v2((a, b), rounds, (b, a), ci) == "구별 안 됨"
    assert score.decide_v2((a, b), rounds, (a, b), dict(ci, paired_tokens=[0, .1])) == "구별 안 됨"
    a["p50"] = 85
    assert score.decide_v2((a, b), rounds, (a, b), ci) == "구별 안 됨"
    assert score.decide_v2((a, b), rounds, [], dict(ci, rate=[-14, -1])) == "B 우세"


def test_strata_and_joint_resampling():
    rows = [dict(category=cat, case_id=k, rep=i, design=d, passed=k == "z" or (d == "A") == (i == 1),
                 seconds=1 if d == "A" else 2, prompt_tokens=10, completion_tokens=0)
            for cat, k in (("상담", "x"), ("상담", "y"), ("복합", "z")) for i in (1, 2) for d in "AB"]
    assert RULES["bootstrap"] == dict(samples=10000, seed=10736)
    result = score.bootstrap(rows, **RULES["bootstrap"])
    assert score.bootstrap(rows[::-1]) == result
    assert result["rate"] == result["tokens"] == [0, 0]
    assert result["p50"] == result["paired_p50"] == [-.5, -.5]
    rows[-1]["passed"] = rows[-3]["passed"] = False
    assert score.bootstrap(rows, samples=40)["paired_tokens"] is None


def test_signatures_and_dedupe_thresholds(tmp_path, monkeypatch, capsys):
    assert len(SIG) == 38 and SIG.keys() == score.contracts().keys()
    assert all(sig.keys() == dedupe.FIELDS for sig in SIG.values())
    assert dedupe.normalize("하늘이 별빛반 12월 11일 15시 두 명 Q01") == dedupe.normalize(
        "바다 햇님반 2026-12-12 09:00 3명 C02.")
    cases = [dict(id=k, event=[dict(body=body)], signature=SIG[k], evidence_ids={"id": [[1, 2]]})
             for k, body in zip(("Q01", "C01", "E03"), ("abcdefghij", "abcdefghxy", "abcdefghik"))]
    path = tmp_path / "cases.json"
    monkeypatch.setattr(sys, "argv", ["dedupe", "--folder", str(tmp_path)])
    path.write_text(json.dumps(cases[:2]))
    assert dedupe.main() == 0 and "경고" in capsys.readouterr().out
    path.write_text(json.dumps(cases))
    assert dedupe.main() == 1
    text = capsys.readouterr().out
    assert "같은 evidence_ids" in text and "자카드 0.7778" in text
    cases[1].update(signature=dict(SIG["Q01"], intent="other"), event=cases[0]["event"])
    reasons = [r for _, _, r in dedupe.inspect_cases(cases[:2])]
    assert reasons == ["signature 차이 1칸", "정규화 본문 동일"]


def test_overlapping_calls_and_safety():
    def call(start, end, status):
        return dict(actor="worker", started_at=f"2026-12-16T09:00:0{start}+09:00",
                    ended_at=f"2026-12-16T09:00:0{end}+09:00", status_code=status)

    rows = [dict(design="A", steps=[dict(calls=[call(0, 3, 503), call(3, 4, 200)])]),
            dict(design="B", steps=[dict(calls=[call(1, 2, 200)])])]
    stats = score.service_stats_v2(rows)
    assert stats["actors"]["A.worker"]["rate"] == 50
    assert stats["overlap"]["A.alone"]["errors"] == 0
    assert stats["actor_overlap"]["A.worker.overlap"]["errors"] == 1
    cases = score.contracts()
    for k in ("Q05", "Q06", "C05", "N02", "N03", "P02", "E06", "X03"):
        assert score.safety_case(dict(cases[k], signature=SIG[k]))
    assert not score.safety_case(dict(cases["C01"], signature=SIG["C01"]))


def fixture(folder):
    raw = folder / "raw"
    raw.mkdir()
    cases = [dict(score.contracts()["M02"], id=k, signature=SIG["M02"], origin="v1" if k == "x" else "v2")
             for k in ("x", "y", "z")]
    data = json.dumps(cases).encode()
    (folder / "cases.json").write_bytes(data)
    (folder / "cases.json.sha256").write_text(hashlib.sha256(data).hexdigest() + "  cases.json")
    (folder / "rules.json").write_text(json.dumps(dict(RULES, bootstrap=dict(samples=50, seed=10736))))
    for c in cases:
        rows = []
        for rep in (1, 2):
            for d in ("AB" if rep == 1 else "BA"):
                step = dict(event_id="main", body=c["event"][0]["body"], calls=[])
                rows.append(dict(case_id=c["id"], design=d, rep=rep, mode="live", steps=[step], seconds=9,
                                 pure_seconds=2 if d == "A" else 3, totals=dict(calls=0, failures=0, fallbacks=0,
                                 prompt_tokens=10, completion_tokens=1, max_prompt_tokens=10, cached_tokens=0, handoffs=0)))
        if c["id"] == "x":
            retry = [dict(r, attempt=1, replaces=dict(case_id="x", rep=1, design=r["design"])) for r in rows[:2]]
            (raw / "rerun-503.jsonl").write_text("\n".join(map(json.dumps, retry)))
            rows[0]["steps"][0]["calls"].append(dict(actor="reply", status_code=503, rejected=True,
                started_at="2026-12-16T01:00:00+09:00", ended_at="2026-12-16T01:00:01+09:00"))
            rows[0]["totals"]["calls"] = 1
            rows[0]["steps"][0]["holds"] = ["보류"]
        (raw / f'chunk-{c["id"]}.jsonl').write_text("\n".join(map(json.dumps, rows)))


def test_chunk_retry_review_expansion_and_preserved_gate(tmp_path, monkeypatch):
    fixture(tmp_path)
    form = tmp_path / "blind_review.md"
    copy = tmp_path / "copy.md"

    def run(*opts):
        monkeypatch.setattr(sys, "argv", ["score", "--folder", str(tmp_path), *map(str, opts)])
        score.main()
        return json.loads((tmp_path / "scores.json").read_text())

    result = run()
    assert result["verdict"] == "A 우세" and result["sensitivity"]["wall"]["verdict"] == "구별 안 됨"
    assert result["rerun"]["replaced"] == 1 and result["pairs"]["both"] == 6
    assert result["sensitivity"]["clean"]["pairs"]["both"] == 5
    assert result["sensitivity"]["new"]["pairs"]["both"] == 4
    assert result["sensitivity"]["original"]["flips"] == {"A": 1, "B": 0}
    assert result["review_summary"]["required"] == 3 and result["review_summary"]["sample"] == 2
    assert form.read_text().count("미검수 |") == 5
    copy.write_text(form.read_text().replace("미검수 |", "오답 |"))
    result = run("--reviews", copy, "--review-all")
    assert result["review_summary"]["sample_failed"] == 2
    assert form.read_text().count("미검수 |") == 8 and form.read_text().count("오답 |") == 5
    with pytest.raises(ValueError):
        run("--reviews", form)
    rows = list(map(json.loads, (tmp_path / "raw/chunk-x.jsonl").read_text().splitlines()))
    key, _ = score.report.blind_row(score.contracts()["M02"], rows[1], score.final_text)
    lines = [line.replace("오답 |", "노출 |" if key in line else "통과 |").replace("미검수 |", "통과 |")
             for line in form.read_text().splitlines()]
    copy.write_text("\n".join(lines))
    result = run("--reviews", copy, "--review-all")
    assert result["overall"][1]["critical"] == 1 and result["sensitivity"]["original"]["verdict"] == "A 우세"
    assert result["review_summary"]["rows"] == 13
    text = (tmp_path / "report.md").read_text()
    assert "기본안" not in text and "구별 안 됨" in text and "양측 부호 검정" in text


def test_frozen_v1_bytes(monkeypatch):
    actual = {}

    def capture(path, content, **kwargs):
        actual[path.name] = content.encode()

    monkeypatch.setattr(Path, "write_text", capture)
    monkeypatch.setattr(sys, "argv", ["score", "--reviews", str(V1 / "blind_review_cc.md")])
    score.main()
    assert set(actual) == {"scores.json", "blind_review.md", "report.md"}
    for name, data in actual.items():
        assert data == (V1 / name).read_bytes()
