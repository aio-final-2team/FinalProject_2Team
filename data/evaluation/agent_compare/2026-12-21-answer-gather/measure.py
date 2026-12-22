"""기존 실제 경로를 한 번씩 실행하고 답변 담당의 시간과 후보를 덧붙인다."""
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from tools.eval_compare import env, real

env.configure()
env.CONTAINER = os.environ['YCCMP_REAL_CONTAINER']
assert env.CONTAINER.startswith('yc-asw-26L-') and env._url().port != 5432
from app.modules.documents import reply_service, tools
from agents.graphs import answer

folder = env.DEFAULT_FOLDER.with_name('2026-12-16-150')
cases_path, output, variant = sys.argv[1:4]
rep = int(sys.argv[4]) if len(sys.argv) > 4 else 1
cases = json.loads(Path(cases_path).read_text())
from types import SimpleNamespace
from functools import partial
fixtures = SimpleNamespace(ROOT=env.ROOT, START=env.START, KST=env.KST, clock=env.clock,
    forecast=env.forecast, law_article=env.law_article, restore=partial(env.restore, folder),
    transcripts=partial(env.transcripts, folder))
with Path(output).open('x') as out:
    for case in cases:
        replies, candidates, gather_tools = [], [], []
        draft, write, call = reply_service.draft_answer, answer.write_answer, tools.RequestToolbox.call
        def timed(incident, item, sources):
            at = perf_counter()
            record = dict(work_type=item.work_type, initial_sources=sources)
            replies.append(record)
            try:
                return draft(incident, item, sources)
            finally:
                record['seconds'] = perf_counter() - at
        def capture(question, chunks, *args, **kwargs):
            candidates.append(dict(question=question, chunks=chunks))
            return write(question, chunks, *args, **kwargs)
        def tool(box, name, args):
            at = perf_counter()
            record = dict(tool=name, args=args)
            gather_tools.append(record)
            try:
                result = call(box, name, args)
                record['result'] = result
                return result
            finally:
                record['seconds'] = perf_counter() - at
        print('[TEST] 시작', variant, case['id'], flush=True)
        with ExitStack() as stack:
            stack.enter_context(patch.object(reply_service, 'draft_answer', timed))
            stack.enter_context(patch.object(answer, 'write_answer', capture))
            stack.enter_context(patch.object(tools.RequestToolbox, 'call', tool))
            row = real.run_case(case, fixtures=fixtures, model_factory=env.Metered)
        row.update(variant=variant, rep=rep, design='A', mode='live', backend='real',
                   commit=os.environ['MEASURE_COMMIT'], model=env.MODEL,
                   answer_runs=replies, answer_candidates=candidates, gather_tools=gather_tools)
        out.write(json.dumps(row, ensure_ascii=False, default=str)+'\n'); out.flush()
        print('[TEST] 종료',variant,case['id'],row['seconds'],row['totals'],flush=True)
