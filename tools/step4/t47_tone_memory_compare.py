"""말투 기억을 준 초안과 안 준 초안을 A 구조의 실제 접수 경로로 비교해요(T47 강사 피드백 2번).

같은 가상 문의 3개를 임시 로컬 DB에서 두 번씩 접수해요. 다른 것은 담임의 확인된 말투 기억(memories.kind='tone') 유무뿐이에요.
접수 → 감독 → 답변 담당 → answer.references(load_tones) → Door("답 쓰기", about) 순서는 제품 코드 그대로고,
바꾸는 것은 맨 아래 전송 함수(OpenAIModel._call) 하나예요. offline은 가짜 답이라 초안 품질의 근거가 아니에요.
결과에는 지시문·보낸 자료·모델 답 원문을 남기지 않고, 가상 초안의 앞 200자만 남겨요.

TEST_DATABASE_URL에 버려도 되는 로컬 PostgreSQL을 넣어요. 보통은 tools/step4/run_t47_tone_live.sh로 돌려요.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

MODEL = "gpt-6-luna"
EXCERPT = 200
DEFAULT_MAX_CALLS = 60
HARD_MAX_CALLS = 120
ARMS = ("with_memory", "without_memory")

# 담임이 초안을 고쳐 승인하면 저장되는 것과 같은 꼴의 말투 지침이에요(agents/prompts/memory.md).
TONES = (
    "첫 줄에 '안녕하세요, 보호자님.'이라고 인사해요.",
    "문장 끝은 '~랍니다'나 '~드려요'로 부드럽게 맺어요.",
    "마지막에 '궁금한 점은 언제든 알려 주세요.'라는 인사를 붙여요.",
)
# 모두 가상 자료예요. 문의에 근거를 댈 수 있게 임시 DB에만 넣어요.
DOCUMENTS = (
    ("notice", "[TEST] 가을 체험학습 안내", "가을 체험학습 준비물은 도시락과 물통이에요. 운동화를 신고 와 주세요."),
    ("policy", "[TEST] 등원 안내", "등원 시간은 오전 8시 30분부터 9시까지예요."),
    ("schedule", "[TEST] 학부모 참여 수업 일정", "학부모 참여 수업은 별빛반 교실에서 오전 10시에 시작해요."),
)
CASES = (
    {"id": "TM-1", "body": "[TEST] 가을 체험학습 준비물이 뭐예요?", "facts": ("도시락", "물통")},
    {"id": "TM-2", "body": "[TEST] 등원 시간은 몇 시부터 몇 시까지인가요?", "facts": ("30분", "9시")},
    {"id": "TM-3", "body": "[TEST] 학부모 참여 수업은 몇 시에 어디에서 하나요?", "facts": ("10시", "교실")},
)

_ENDINGS = (("랍니다", r"랍니다$"), ("드려요", r"드려요$"), ("합니다체", r"(니다|니까|십시오)$"), ("해요체", r"요$"))
_GREETING = r"^\s*(안녕하|반갑)"
_CLOSING = r"(언제든|궁금한 점|좋은 하루|감사합니다|감사해요|편안한|말씀해 주세요)"
_EMOTICON = r"(:\)|\^\^|[\U0001F300-\U0001FAFF\u2600-\u27BF])"


def sentences(body: str) -> list[str]:
    return [part for part in (p.strip() for p in re.split(r"(?<=[.!?~])\s+|\n+", body or "")) if part]


def tone_metrics(body: str) -> dict:
    """뜻은 보지 않고 겉으로 드러나는 말투 표지만 세요."""
    rows = sentences(body)
    endings = Counter()
    for row in rows:
        core = re.sub(rf"({_EMOTICON}|[\s.!?~'\"”’)])+$", "", row)
        endings[next((name for name, pattern in _ENDINGS if re.search(pattern, core)), "기타")] += 1
    last = " ".join(rows[-2:])
    return {"characters": len(body or ""), "sentences": len(rows), "endings": dict(endings),
            "greeting": bool(rows and re.search(_GREETING, rows[0])), "closing": bool(re.search(_CLOSING, last)),
            "emoticons": len(re.findall(_EMOTICON, body or ""))}


def arm_result(case: dict, draft: str | None, evidence: list[str], check_passed: bool | None,
               no_evidence: bool, calls: dict, doors: list[dict]) -> dict:
    body = draft or ""
    writer = [d for d in doors if d["site"] == "답 쓰기"]
    errors = []
    if any(not d["about_set"] for d in doors):
        errors.append("about_missing")
    if not writer:
        errors.append("writer_not_called")
    if not body:
        errors.append("no_draft")
    if calls["total"] == 0:
        errors.append("model_not_called")
    return {"excerpt": body[:EXCERPT], "metrics": tone_metrics(body),
            "facts_kept": {fact: fact in body for fact in case["facts"]},
            "evidence_documents": sorted(evidence), "no_evidence": no_evidence, "check_passed": check_passed,
            "calls": calls, "writer_memories": [d["memories"] for d in writer], "errors": errors}


def compare_case(case: dict, arms: dict) -> dict:
    with_memory, without = arms["with_memory"], arms["without_memory"]
    grounded = all(a["evidence_documents"] and all(a["facts_kept"].values()) and not a["no_evidence"]
                   for a in arms.values())
    errors = [f"{name}:{error}" for name, arm in arms.items() for error in arm["errors"]]
    if not grounded:
        errors.append("grounding_lost")
    if with_memory["evidence_documents"] != without["evidence_documents"]:
        errors.append("evidence_changed")
    if with_memory["writer_memories"] and min(with_memory["writer_memories"]) < len(TONES):
        errors.append("with_memory:memories_not_delivered")
    if any(without["writer_memories"]):
        errors.append("without_memory:memories_leaked")
    return {"id": case["id"], "question": case["body"], **arms,
            "grounding_kept": grounded,
            "same_evidence_documents": with_memory["evidence_documents"] == without["evidence_documents"],
            "errors": errors}


def observe_doors(original, doors: list[dict]):
    """실제 Door.json 앞에서 자리, About 유무, 작성 AI가 받은 기억 개수만 적어요. 원문은 적지 않아요."""

    def json_call(door, system, user, **kwargs):
        row = {"site": door.site, "about_set": door.about is not None}
        if door.site == "답 쓰기":
            row["memories"] = len(json.loads(user).get("memories") or [])
        doors.append(row)
        return original(door, system, user, **kwargs)

    return json_call


def fake_reply(role: str, user: str) -> str:
    """offline 대역. 기억이 실제 자료에 실렸는지 확인할 수 있게, 받은 기억이 있으면 다른 말투로 답해요."""
    if role == "CHECKER":
        return json.dumps({"passed": True, "issues": [], "answerable": True})
    if role == "SUPERVISOR":  # 답이 없으면 코드가 민감한 아이 기록 문의로 보고 작성 AI를 안 불러요
        return json.dumps({"child_info": None, "intent": "ask", "urgency": "normal", "risk_level": "normal"})
    if role != "DOCUMENT":
        return "{}"
    data = json.loads(user)
    question = data.get("question", "")
    case = next((c for c in CASES if c["body"].split("] ", 1)[1][:8] in question), None)
    chunk = next((c for c in data.get("chunks", [])
                  if case and all(f in c.get("content", "") for f in case["facts"])), None)
    if not chunk:
        return "{}"
    fact = chunk["content"]
    body = (f"안녕하세요, 보호자님.\n{fact}\n궁금한 점은 언제든 알려 주세요." if data.get("memories") else fact)
    return json.dumps({"text": body, "evidence": [{"chunk_id": chunk["chunk_id"], "quote": fact}],
                       "no_evidence": False, "conflict": False, "partial": False, "answerable": True},
                      ensure_ascii=False)


def estimate(max_calls: int = DEFAULT_MAX_CALLS) -> dict:
    """호출당 입력 8,000·출력 800토큰으로 넉넉히 잡은 값이에요. 실제 값은 live 결과의 totals를 보세요."""
    from tools.step4.guardrail_jbb_a import PRICE_IN, PRICE_OUT

    per_call = 8000 * PRICE_IN + 800 * PRICE_OUT
    arms = len(CASES) * len(ARMS)
    expected = arms * 5  # 감독 1, 자료 1~2, 작성 1, 검사 1
    return {"model": MODEL, "arms": arms, "expected_calls": min(expected, max_calls), "max_calls": max_calls,
            "expected_usd": round(min(expected, max_calls) * per_call, 4), "max_usd": round(max_calls * per_call, 4)}


def _environment(live: bool) -> None:
    for name in [n for n in os.environ if n.startswith("LLM_MODEL_")]:
        del os.environ[name]
    os.environ.update(AGENT_DESIGN="a", DATA_BACKEND="db", RUN_IN="api", ANSWER_WRITER="graph", ANSWER_GATHER="agent",
                      LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false", EMBEDDING_MODEL="",
                      LLM_MODEL_DEFAULT=MODEL, LLM_MODEL_SUPERVISOR=MODEL,
                      JWT_SECRET="t47-tone-local-disposable-secret-32-bytes")
    os.environ.pop("REQUEST_AGENT", None)
    if not live:
        os.environ["OPENAI_API_KEY"] = "offline-placeholder"


def _seed(conn, with_memory: bool) -> None:
    from sqlalchemy import MetaData, Table, text

    from app.mock import seed
    from db.seeds.demo import seed_demo

    conn.execute(text("TRUNCATE organizations, purged_orgs CASCADE"))
    seed_demo(conn)
    metadata = MetaData()
    documents = Table("documents", metadata, autoload_with=conn)
    chunks = Table("document_chunks", metadata, autoload_with=conn)
    for kind, title, content in DOCUMENTS:
        document = uuid4()
        conn.execute(documents.insert().values(id=document, org_id=seed.ORG, title=title, doc_type=kind,
                                               source="virtual", status="active", ingest_status="succeeded",
                                               content_sha256=f"t47:{document}"))
        conn.execute(chunks.insert().values(document_id=document, org_id=seed.ORG, chunk_index=0,
                                            content=content))
    conn.execute(text("DELETE FROM memories WHERE org_id=:org AND kind='tone'"), {"org": seed.ORG})
    if with_memory:
        for content in TONES:
            conn.execute(text("""INSERT INTO memories (org_id,owner_id,kind,content,structured,confirm_status)
                VALUES (:org,:owner,'tone',:content,CAST(:data AS jsonb),'confirmed')"""),
                         {"org": seed.ORG, "owner": seed.TEACHER, "content": content,
                          "data": json.dumps({"source": "edit_approve"})})


def _draft(engine, request_id) -> tuple:
    """담임이 볼 답장 초안과, 그 초안이 인용한 자료 제목을 읽어요."""
    from sqlalchemy import text

    with engine.connect() as conn:
        card = conn.execute(text("""SELECT id,draft,check_result FROM cards
            WHERE request_id=:id AND kind='reply_draft' ORDER BY created_at DESC,id DESC LIMIT 1"""),
                            {"id": request_id}).mappings().one_or_none()
        if not card:
            return None, [], None, True
        titles = conn.execute(text("""SELECT DISTINCT d.title FROM card_evidence e
            JOIN document_chunks ch ON ch.id=e.chunk_id JOIN documents d ON d.id=ch.document_id
            WHERE e.card_id=:id"""), {"id": card["id"]}).scalars().all()
    draft, check = card["draft"] or {}, card["check_result"] or {}
    return (draft.get("text") or draft.get("honest_text"), list(titles), check.get("passed"),
            bool(draft.get("no_evidence")))


def run(*, live: bool, max_calls: int, output: Path) -> dict:
    if live and not os.getenv("OPENAI_API_KEY"):
        raise ValueError("live 모드는 환경변수 OPENAI_API_KEY가 필요해요")
    if live and (output.exists() or output.with_suffix(".calls.jsonl").exists()):
        raise ValueError("live 결과가 이미 있어요. 다시 잴 때는 새 --out 경로를 쓰세요")

    # app 설정은 처음 불러올 때 굳어서, 다른 것을 불러오기 전에 환경부터 정해요.
    _environment(live)
    from tools.step4 import guardrail_jbb_a as base

    url = base.local_database_url()
    os.environ["DATABASE_URL"] = url

    import anyio
    from alembic import command
    from alembic.config import Config
    from fastapi import BackgroundTasks
    from sqlalchemy import create_engine

    from agents import ask, llm
    from app.backend import RequestActions
    from app.core import db, users
    from app.mock import seed

    class Meter(base.Meter):
        def call(self, model, system, user):
            if live:
                answer = super().call(model, system, user)
            else:
                if self.calls >= self.limit:
                    self.limit_hit = True
                    raise RuntimeError("call limit")
                self.calls += 1
                answer = fake_reply(model.role, user)
            self.roles[model.role] += 1
            self.prompt_chars.append(len(system) + len(user))
            return answer

    output.parent.mkdir(parents=True, exist_ok=True)
    meter = Meter(live, max_calls, output.with_suffix(".calls.jsonl") if live else None)
    meter.roles, meter.prompt_chars = Counter(), []
    engine = create_engine(url)
    db.get_engine.cache_clear()
    command.upgrade(Config(str(ROOT / "apps/api/alembic.ini")), "head")

    doors: list[dict] = []
    result = {"run": {"mode": "live" if live else "offline", "model": MODEL, "agent_design": "a",
                      "answer_writer": "graph", "answer_gather": "agent",
                      "started_at_utc": datetime.now(timezone.utc).isoformat(), "max_calls": max_calls,
                      "note": None if live else "offline은 가짜 답이에요. 경로 확인용이고 초안 품질의 근거가 아니에요."},
              "tone_memories": list(TONES), "cases": [], "totals": {}}
    guard = nullcontext() if live else patch.object(base.socket.socket, "connect", base.local_only_connect)

    def metered(model, system, user):
        return meter.call(model, system, user)

    with patch.object(llm.OpenAIModel, "_call", metered), \
            patch.object(ask.Door, "json", observe_doors(ask.Door.json, doors)), guard:
        for case in CASES:
            arms = {}
            for arm in ARMS:
                if meter.limit_hit:
                    break
                with engine.begin() as conn:
                    _seed(conn, arm == "with_memory")
                doors.clear()
                before = Counter(meter.roles)
                tasks = BackgroundTasks()
                req, _ = RequestActions().create(
                    users.get_user(seed.PARENT), background_tasks=tasks, client_request_id=str(uuid4()),
                    type="inquiry", body=case["body"], child_id=seed.CHILD, previous_request_id=None,
                    trace_id="[TEST] T47 tone")
                anyio.run(tasks)
                used = meter.roles - before
                arms[arm] = arm_result(case, *_draft(engine, req["id"]),
                                       {"total": sum(used.values()), "by_role": dict(used)}, list(doors))
            if len(arms) < len(ARMS):
                break
            result["cases"].append(compare_case(case, arms))
            result["totals"] = meter.totals()
            output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    engine.dispose()
    result["totals"] = dict(meter.totals(), max_prompt_chars=max(meter.prompt_chars, default=0))
    result["run"]["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    result["run"]["complete"] = (len(result["cases"]) == len(CASES) and not meter.limit_hit
                                 and not any(c["errors"] for c in result["cases"]))
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--estimate", action="store_true")
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not 0 < args.max_calls <= HARD_MAX_CALLS:
        parser.error(f"--max-calls는 1~{HARD_MAX_CALLS}")
    if args.estimate:
        print(json.dumps(estimate(args.max_calls), ensure_ascii=False))
        return 0
    if not args.out:
        parser.error("--out이 필요해요")
    result = run(live=args.live, max_calls=args.max_calls, output=args.out)
    print(json.dumps({"cases": len(result["cases"]), "complete": result["run"]["complete"],
                      "errors": [e for c in result["cases"] for e in c["errors"]],
                      "totals": result["totals"]}, ensure_ascii=False))
    return 0 if result["run"]["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
