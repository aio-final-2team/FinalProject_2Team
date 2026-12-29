"""12월 17일·23일 가상 문항을 두 코드 판에 번갈아 넣어요. 실제 AI를 불러요."""
import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

P17 = Path('data/evaluation/결정_근거/2026-12-17/상담·일정-11/measure.py')
P23 = Path('data/evaluation/결정_근거/2026-12-23/상담_시간_구절만/재기.py')


def assigned(path, name):
    node = next(n.value for n in ast.walk(ast.parse(path.read_text()))
                if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets))
    return eval(compile(ast.Expression(node), str(path), 'eval'), {'__builtins__': {}, 'dict': dict})


def worker(args):
    sys.path[:0] = [str(args.code / 'apps/api'), str(args.code)]
    from datetime import datetime
    from agents import llm
    from app.core import ai_runs
    from app.core.schedule import KST
    from app.modules.consultations import slots
    ai_runs.record = lambda **kwargs: None
    calls = []
    original = llm.OpenAIModel._call

    def recorded(model, system, user):
        row = dict(model=model.name, system=system, user=json.loads(user))
        calls.append(row)
        try:
            response = original(model, system, user)
            row['raw_answer'] = response.choices[0].message.content
            return response
        except Exception as exc:
            row['error'] = type(exc).__name__
            raise
    llm.OpenAIModel._call = recorded
    try:
        if args.suite == '12-17':
            body, expected = assigned(args.material / P17, 'examples')[args.case]
            got = slots.read_preference(body, datetime(2026, 12, 17, 10, tzinfo=KST),
                                        model=llm.OpenAIModel('SUPERVISOR', timeout=8.0, retry_delays=()))
            result = dict(text=body, expected=expected, actual=got, exact=got == expected)
        else:
            import runpy
            material = runpy.run_path(str(args.material / P23))
            story, wish = divmod(args.case, len(material['WISHES']))
            result = material['one']((args.turn, story, material['WISHES'][wish]))
        return dict(result=result, calls=calls, call_count=len(calls))
    except Exception as exc:
        return dict(error=type(exc).__name__, calls=calls, call_count=len(calls))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', type=Path)
    parser.add_argument('--after', type=Path)
    parser.add_argument('--material', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--resume', type=Path)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--code', type=Path)
    parser.add_argument('--suite', choices=['12-17', '12-23'])
    parser.add_argument('--case', type=int)
    parser.add_argument('--turn', type=int)
    args = parser.parse_args()
    if args.code:
        print(json.dumps(worker(args), ensure_ascii=False, default=str))
        return
    if not args.before or not args.after or not args.out or args.repeat < 1:
        parser.error('--before, --after, --out 및 양의 --repeat 필요')
    counts = {'12-17': len(assigned(args.material / P17, 'examples')),
              '12-23': len(assigned(args.material / P23, 'STORIES')) * len(assigned(args.material / P23, 'WISHES'))}
    # 구절이 모두 추출되고 오류가 없을 때: 12/17 한 번, 12/23 분류 한 번+전체/구절 두 번.
    plan = dict(before=str(args.before), after=str(args.after), repeat=args.repeat, cases=counts,
                ordinary_calls=args.repeat * 2 * (counts['12-17'] + 3 * counts['12-23']),
                max_calls_with_format_and_transport_retries=args.repeat * (3 * counts['12-17'] + 18 * counts['12-23']))
    print('' + json.dumps(plan, ensure_ascii=False), file=sys.stderr)
    if args.dry_run:
        return
    args.out.parent.mkdir(parents=True, exist_ok=True)
    total, rows = 0, []
    if args.resume:
        rows = [json.loads(line) for line in args.resume.read_text(encoding='utf-8').splitlines() if line.strip()]
    done = {(r['suite'], r['revision'], r['turn'], r['case']) for r in rows}
    jobs = [(suite, label, turn, case, code) for suite, count in counts.items() for turn in range(1, args.repeat + 1)
            for case in range(count) for label, code in [('before', args.before), ('after', args.after)]
            if (suite, label, turn, case) not in done]

    def one(job):
        suite, label, turn, case, code = job
        env = dict(os.environ, LANGSMITH_TRACING='false', PYTHONPATH=f'{code}/apps/api:{code}')
        ran = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--code', str(code), '--material', str(args.material),
                              '--suite', suite, '--case', str(case), '--turn', str(turn)], env=env, cwd=code, capture_output=True, text=True)
        if ran.returncode:
            raise RuntimeError(f'{suite} {label} {case}: {ran.stderr[-2000:]}')
        return dict(suite=suite, revision=label, turn=turn, case=case, **json.loads(ran.stdout))
    from concurrent.futures import ThreadPoolExecutor
    with args.out.open('x', encoding='utf-8') as out, ThreadPoolExecutor(4) as pool:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
        for row in pool.map(one, jobs):
            total += row['call_count']
            out.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
            out.flush()
    print('actual_http_calls=' + str(total))


if __name__ == '__main__':
    main()
