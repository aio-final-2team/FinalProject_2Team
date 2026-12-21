"""확대 시험의 전송·실행·복원 경로를 실제 모델과 DB 없이 확인해요."""

import json
import sys
from contextlib import nullcontext
from datetime import datetime
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agents import llm
from app.core.field_crypto import is_encrypted
from app.core.pii_fields import codec_row
from db.seeds import documents
from tools.eval_compare import env, merge, rerun, run, seed_extra

RETRY = dict(max_retries=4, delays=[2, 4, 8, 16], jitter=.3, cap=30, seed=10736,
             window=20, threshold=.1, cooldown=120)


def failure(code):
    exc = RuntimeError()
    exc.status_code = code
    return exc


@pytest.fixture
def transport(monkeypatch):
    client = MagicMock()
    create = client.return_value.__enter__.return_value.chat.completions.create
    create.return_value = SimpleNamespace(model="model", usage=None,
                                          choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))])
    monkeypatch.setattr("openai.OpenAI", client)
    clock = SimpleNamespace(now=0)

    def sleep(seconds):
        clock.now += seconds

    monkeypatch.setattr(env, "time", SimpleNamespace(perf_counter=lambda: clock.now))
    return create, sleep


def test_retries_and_transport_budget(transport):
    create, sleep = transport
    waits = []
    for _ in range(2):
        create.side_effect = [failure(503), failure(429), TimeoutError(), failure(500), create.return_value]
        calls, budget = [], run.Budget(5)
        model = env.Metered("GATHER", calls, budget.reserve, window=env.RetryWindow(RETRY), sleep=sleep)
        assert model.json("JSON", "[TEST]") == {"ok": True}
        assert not budget.remaining
        assert [c["rejected"] for c in calls] == [True] * 4 + [False]
        assert all(datetime.fromisoformat(c["started_at"]) <= datetime.fromisoformat(c["ended_at"]) for c in calls)
        waits.append([c["retry_wait"] for c in calls])
        row = json.loads(json.dumps(dict(seconds=100, steps=[dict(calls=calls)])))
        assert run.pure_seconds(row) == pytest.approx(100 - sum(waits[-1]))
    assert waits[0] == waits[1]
    assert all(.7 * d <= w <= 1.3 * d for d, w in zip([0, 2, 4, 8, 16], waits[0], strict=True))
    assert env.RetryWindow(RETRY).delay(100) == 30


@pytest.mark.parametrize("code,count", [(503, 5), (400, 1)])
def test_retry_limit_and_permanent_error(transport, code, count):
    create, sleep = transport
    create.side_effect = failure(code)
    calls = []
    with pytest.raises(llm.ModelError):
        env.Metered("DEFAULT", calls, window=env.RetryWindow(RETRY), sleep=sleep).json("JSON", "[TEST]")
    assert len(calls) == count and calls[-1]["rejected"] == (code == 503)


def test_shared_window_threshold_and_recovery(transport):
    create, sleep = transport
    window = env.RetryWindow(RETRY)
    for code in [200] * 18 + [503] * 2:
        window.record(code)
    assert window.remaining() == 0
    create.side_effect = [failure(503), create.return_value, create.return_value]
    calls = []
    for role in ("DEFAULT", "GATHER"):
        env.Metered(role, calls, window=window, sleep=sleep).json("JSON", "[TEST]")
    assert calls[1]["cooldown"] + calls[1]["retry_wait"] == pytest.approx(120)
    assert calls[2]["cooldown"] == 0


def test_pure_seconds_unions_overlaps_and_preserves_missing():
    calls = [dict(started_mono=2, ended_mono=5, rejected=True),
             dict(started_mono=4, ended_mono=6, rejected=True),
             dict(started_mono=7, ended_mono=9, rejected=False, retry_wait=3),
             dict(started_mono=12, ended_mono=13, rejected=True, cooldown=2)]
    row = dict(seconds=15, steps=[dict(calls=calls)])
    assert run.pure_seconds(row) == 7  # [2,7) + [10,13)
    assert run.pure_seconds(dict(row, seconds=None)) is None


def test_order_chunk_cli_and_demo_once(tmp_path, monkeypatch, transport):
    cases = [dict(id=k, category="시연" if k == "demo" else "포토",
                  event=[dict(id=k, body="사진", triggers=["photo"])]) for k in ["a", "demo", "b", "c", "d"]]
    source = tmp_path / "cases.json"
    source.write_text(json.dumps(cases))
    (tmp_path / "rules.json").write_text(json.dumps(dict(version=2, retry=RETRY)))
    (tmp_path / "order.json").write_text(json.dumps(["c", "demo", "b", "a", "d"]))
    assert [c["id"] for c in run.ordered_cases(source, tmp_path, (2, 2))] == ["a", "d"]
    with pytest.raises(ValueError):
        run.ordered_cases(source, tmp_path, (3, 2))
    monkeypatch.setattr(env, "configure", lambda: None)
    monkeypatch.setattr(env, "up", MagicMock())
    monkeypatch.setattr(env, "restore", lambda folder: nullcontext(None))
    monkeypatch.setattr(sys, "argv", ["run", "--offline", "--folder", str(tmp_path), "--chunk", "1/2", "--jobs", "2"])
    assert run.main() == 0
    env.up.assert_called_once_with(tmp_path)
    output, = (tmp_path / "offline").glob("*chunk-1-of-2.jsonl")
    rows = list(map(json.loads, output.read_text().splitlines()))
    assert len(rows) == 10 and all(r["seconds"] == r["pure_seconds"] for r in rows)
    for key, order in [("c", "ABBA"), ("demo", "AB"), ("b", "ABBA")]:
        assert "".join(r["design"] for r in rows if r["case_id"] == key) == order
    smoke = tmp_path / "smoke"
    smoke.mkdir()
    (smoke / "extra.json").write_text(json.dumps([dict(cases[0], id="extra")]))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-only")
    monkeypatch.setattr(sys, "argv", ["run", "--live", "--folder", str(tmp_path), "--cases", "smoke/extra.json",
                                     "--reps", "1"])
    assert run.main() == 0
    a, b = map(json.loads, (smoke / "live-AB.jsonl").read_text().splitlines())
    assert (a["design"], b["design"]) == ("A", "B")
    assert all(row["steps"][0]["calls"][0]["started_at"] for row in (a, b))
    assert not (tmp_path / "raw").exists()
    (tmp_path / "order.json").write_text('["a","a","a","a","a"]')
    with pytest.raises(ValueError):
        run.ordered_cases(source, tmp_path, None)


def test_seed_order_defaults_and_transcripts(tmp_path, monkeypatch):
    conn = MagicMock()
    for n in (10, 2):
        seed = tmp_path / f"parts/b{n}/seed"
        (seed / "docs").mkdir(parents=True)
        (seed / "transcripts").mkdir()
        (seed / "transcripts" / f"script-{n}.txt").write_text("교사: 안녕하세요\n")
        (seed / "docs" / f"{n}.md").touch()
        (seed / "rows.json").write_text(json.dumps({"cards": [{"draft": {"ok": True}}],
                                                    "requests": [{"body": str(n)}]}))
    base = documents.fixture_files()

    def seed_docs(connection):
        assert connection is conn and documents.fixture_files() == base + seed_extra.documents_in(tmp_path)
        return {"added": ["2", "10"]}

    monkeypatch.setattr(documents, "seed_documents", seed_docs)
    monkeypatch.setattr(documents, "seed_vectors", MagicMock(), raising=False)  # develop에는 #544 뒤에 생김
    seed_extra.apply(conn, tmp_path)
    documents.seed_vectors.assert_called_once_with(conn)
    queries = [(str(sql), json.loads(args["data"])) for (sql, args), _ in conn.execute.call_args_list]
    assert [sql.split()[2] for sql, _ in queries] == ["requests", "cards"] * 2
    assert all(is_encrypted(data["body"]) for _, data in queries[::2])
    # SQL 바인딩은 저장 형식이에요. 시드 순서·내용은 원래 컬럼으로 복원해 비교해요.
    queries = [(sql, codec_row(data, sql.split()[2], decrypting=True)) for sql, data in queries]
    assert [data["body"] for _, data in queries[::2]] == ["2", "10"]
    assert queries[1][1]["draft"] == {"ok": True}
    assert env.transcripts(tmp_path)["script-2"] == "교사: 안녕하세요"
    assert "script-2" not in env.transcripts()
    assert env.template_name(tmp_path) != env.template_name(run.OUTPUT) == "yccmp_seed"
    db, url = MagicMock(), env.URL.create("postgresql", database="postgres")
    db.execute.return_value.fetchone.return_value = None
    monkeypatch.setattr(env, "_seed", MagicMock())
    env._prepare_template(db, url, tmp_path, new_container=False)
    env._seed.assert_called_once_with(url.set(database=env.template_name(tmp_path)), tmp_path)
    assert [args[0].as_string().split()[0] for args, _ in db.execute.call_args_list[1:]] == ["CREATE", "ALTER"]
    db.execute.return_value.fetchone.return_value = (1,)
    env._prepare_template(db, url, tmp_path, new_container=False)
    assert env._seed.call_count == 1
    with pytest.raises(ValueError):
        seed_extra.insert_rows(conn, {"organizations": []})


def test_merge_template_and_missing_placeholders(tmp_path, monkeypatch, capsys):
    part = tmp_path / "parts/b1"
    part.mkdir(parents=True)
    (part / "review.md").write_text("| T1 | 행사 | 근거 |")
    sample = dict(id="T1", category="행사", origin="v2", evidence_ids={"card": [["doc:NT-2026-36#2", 5]]})
    (part / "cases.json").write_text(json.dumps([sample]))
    originals = json.loads((run.OUTPUT / "cases.json").read_text())
    (tmp_path / "v1_signatures.json").write_text(json.dumps({c["id"]: {"key": c["id"]} for c in originals}))
    monkeypatch.setattr(env, "template_ready", lambda folder: False)
    assert merge.merge(tmp_path) == 0
    order = (tmp_path / "order.json").read_bytes()
    assert len(set(json.loads(order))) == len(originals) + 1
    conn = MagicMock()
    doc = documents.parse_document((documents.FIXTURES / "notice/NT-2026-36.md").read_text())
    conn.execute.return_value = [(doc.content_sha256, 1, 900)]
    engine = SimpleNamespace(connect=lambda: nullcontext(conn))
    monkeypatch.setattr(env, "template_ready", lambda folder: True)
    monkeypatch.setattr(env, "restore", lambda folder: nullcontext(engine))
    assert merge.merge(tmp_path) == 0
    cases = json.loads((tmp_path / "cases.json").read_text())
    assert cases[-1]["evidence_ids"]["card"] == [[900, 5]]
    assert all(c["origin"] == "v1" and c["signature"]["key"] == c["id"] for c in cases[:-1])
    assert (tmp_path / "order.json").read_bytes() == order
    assert "| T1 | 행사 |" in (tmp_path / "CASES_REVIEW.md").read_text()
    conn.execute.return_value = []
    assert merge.merge(tmp_path) == 1
    assert "T1 doc:NT-2026-36#2" in capsys.readouterr().out


def test_rerun_rounds_keep_all_attempts_and_first_clean_pair(tmp_path, monkeypatch):
    cases = {key: dict(id=key, category="행사") for key in ("x", "y", "z")}

    def pair(case, rep):
        for design in "AB" if rep == 1 else "BA":
            affected = design == "B" and (case["id"] == "y" or case["id"] == "x" and pause.call_count < 2)
            calls = [{"status_code": 503}, {}] if affected else [{}]
            yield dict(case_id=case["id"], rep=rep, design=design, mode="live", steps=[dict(calls=calls)])

    pause, out = MagicMock(), StringIO()
    monkeypatch.setattr(rerun, "time", SimpleNamespace(sleep=pause))
    for key, rep in [("x", 2), ("y", 1), ("z", 1)]:
        (tmp_path / f"{key}.jsonl").write_text("\n".join(map(json.dumps, pair(cases[key], rep))))
    pending = rerun.targets(tmp_path, cases, "live")
    assert pending == [("x", 2), ("y", 1)]
    rerun.measure(pending, cases, SimpleNamespace(pair=pair), out)
    assert [args[0] for args, _ in pause.call_args_list] == [60] * 3
    rows = list(map(json.loads, out.getvalue().splitlines()))
    assert [r["attempt"] for r in rows] == [1] * 4 + [2] * 4 + [3] * 2
    assert "".join(r["design"] for r in rows) == "BAABBAABAB"
    assert all(r["replaces"] == {k: r[k] for k in ("case_id", "rep", "design")} for r in rows)
