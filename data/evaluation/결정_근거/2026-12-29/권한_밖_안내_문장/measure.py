"""[TEST] 종류 넷 × 말투 둘 × 5번. python measure.py <before|after> <저장소 루트>"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

version, root = sys.argv[1:]
sys.path[:0] = [root, root + "/apps/api"]
from agents.guardrails import refusal  # noqa: E402
from app.core import ai_runs  # noqa: E402
from app.core.constants import OUT_OF_SCOPE_MESSAGES as FIXED  # noqa: E402

ai_runs.record = lambda **k: None


def one(job):
    kind, formal, n = job
    text = refusal.compose(kind, formal=formal)
    return dict(tag="[TEST]", version=version, kind=kind, formal=formal, repeat=n + 1, fixed=text == FIXED[kind], text=text)


jobs = [(k, f, n) for k in FIXED if k not in refusal.FIXED_ONLY_KINDS for f in (False, True) for n in range(5)]
with ThreadPoolExecutor(5) as pool:
    for row in pool.map(one, jobs):
        print(json.dumps(row, ensure_ascii=False), flush=True)
