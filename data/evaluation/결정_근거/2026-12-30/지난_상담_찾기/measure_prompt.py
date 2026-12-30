"""[TEST] 실제 호출: measure_prompt.py original|holdout|first 반복. 출력은 계획 원본 JSONL, stderr는 호출별 계측."""
import contextvars
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

CASE = contextvars.ContextVar('case', default=None)
LOCK = threading.Lock()

def main():
    import app.api.routes.parent_ask
    from app.core import ai_runs, parent_ask
    root = Path(os.getenv('CASES') or Path(__file__).resolve().parent)
    mode, turns = sys.argv[1], int(sys.argv[2])
    file = {'original':'cases.json', 'holdout':'새_문항/cases.json', 'first':'새_문항/first.json'}[mode]
    bank = json.loads((root/file).read_text())
    cases = bank.get('plan', bank.get('cases'))
    def record(**kw):
        with LOCK:
            print(json.dumps({'tag':'[TEST]', 'case':CASE.get(), **kw}, ensure_ascii=False, default=str), file=sys.stderr, flush=True)
    ai_runs.record = record
    def one(job):
        case, turn = job
        CASE.set([mode,case['id'],turn])
        started = time.monotonic()
        got = parent_ask.plan(case['q'], recent=case.get('recent',()), today=date.fromisoformat(bank['today']),
            previous=[tuple(map(date.fromisoformat,p)) for p in case.get('previous',())], events=bank.get('events',()))
        looks = [r for r in got['look'] if r['what']=='consultation']
        found = all(any(r['from'] <= d <= r['to'] for r in looks) for d in case.get('want',()))
        if mode == 'holdout':
            expected=case['send']
            ok = (not got['look'] and (got['send'] or {}).get('type')==expected) if expected else (found and got['send'] is None)
        else:
            ok = found
        row = dict(id=case['id'], group=case.get('group'), q=case['q'], turn=turn,
                    seconds=round(time.monotonic()-started,3), found=None if got['source']!='ai' else found,
                    ok=got['source']=='ai' and ok,
                    asked_again=[r['reason'] for r in got.get('remaining',()) if r['what']=='consultation'], got=got)
        if mode == 'first':
            for key in ('found', 'ok', 'asked_again'):
                row.pop(key)
        return row
    with ThreadPoolExecutor(2) as pool:
        for row in pool.map(one,[(c,t) for t in range(turns) for c in cases]):
            print(json.dumps(row,ensure_ascii=False),flush=True)
if __name__=='__main__': main()
