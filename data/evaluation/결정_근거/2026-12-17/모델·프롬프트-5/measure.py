"""[TEST] 외부 요청 없이 공통 호출부의 재시도와 대기 시간을 확인해요."""
import json
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import patch

from agents import llm


class Failure(Exception):
    def __init__(self, status):
        self.status_code = status


def case(group, n, repeat, retries):
    # 매 반복마다 성공 응답과 빠른 실패의 소요 시간을 달리해요.
    attempts, waits = [], []
    failures = 1 + n % 3
    delays = llm.RETRY_DELAYS[:retries]
    model = llm.OpenAIModel("CHECKER", sleep=waits.append, retry_delays=delays)

    def create(**kwargs):
        if len(attempts) < failures:
            if group == "slow":
                attempts.append(["timeout", model.timeout])
                raise TimeoutError()
            status = [429, 503, "connection"][(n // 3 + repeat) % 3]
            attempts.append([status, [0.25,0.5,0.75][repeat]])
            if status == "connection":
                raise ConnectionFailure()
            raise Failure(status)
        attempts.append(["ok", [1,2,3][repeat]])
        return Obj(choices=[Obj(message=Obj(content='{"ok":true}'))])

    def sdk(timeout, max_retries):
        assert timeout == 30 and max_retries == 0
        return Obj(chat=Obj(completions=Obj(create=create)))

    with patch("openai.OpenAI", sdk):
        try:
            ok = model.json("[TEST]", "[TEST]")["ok"]
        except llm.ModelError:
            ok = False
    assert ok == (failures <= retries) and tuple(waits) == delays[:failures]
    return dict(group=group, case=n+1, repeat=repeat+1, failures=failures, retries=retries, ok=ok,
                attempts=attempts, waits=waits, seconds=sum(a[1] for a in attempts)+sum(waits))


ConnectionFailure = type("APIConnectionError", (Exception,), {})
rows, summary = [], []
for group in ("slow","transient"):
    for limit in (0,1,2):
        batch = [case(group, n, repeat, limit) for repeat in range(3) for n in range(30)]
        rows.extend(batch)
        summary.append(dict(group=group, retries=limit, ok=sum(r["ok"] for r in batch),
                            attempts=sum(len(r["attempts"]) for r in batch),
                            seconds=sum(r["seconds"] for r in batch), max_s=max(r["seconds"] for r in batch),
                            backoff_s=sum(sum(r["waits"]) for r in batch)))
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2)+"\n")
print("[TEST]", summary)
