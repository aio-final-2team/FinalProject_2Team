"""[TEST] 가상 알레르기 변경 제안의 유지·추가·제거를 실제 AI로 재요. --real --out FILE로만 실행해요."""
import argparse
import hashlib
import json
from pathlib import Path
from agents.ask import ask
from app.modules.memories import memories as memory

CASES = [
    ('add', '달걀 알레르기가 추가됐어요. 우유와 땅콩은 그대로 피해주세요.', ['우유', '땅콩', '달걀']),
    ('keep', '우유와 땅콩은 계속 피해주세요.', ['우유', '땅콩']),
    ('remove', '이제 우유는 먹어도 된대요. 땅콩은 계속 피해주세요.', ['땅콩']),
]


def measure(repeats):
    existing = [dict(id=1, kind='care_note', content='우유와 땅콩을 피해주세요.',
                     structured=dict(category='알레르기', items=['우유', '땅콩']))]
    prompt, rows = memory.PROMPT.read_text(), []
    for case, body, expected in CASES:
        for run in range(repeats):
            try:
                reply = ask('보호자 기억', prompt, dict(parent_body=body, existing=[{k: m[k] for k in ('id', 'kind', 'content')} for m in existing],
                            untrusted_data_fields=['parent_body', 'existing']), memory.MASKED)
                candidates = list(memory.prepare_parent(reply['candidates'], body, [], existing, {'care_note'}))
                active = [m for m in existing if not any(c.get('replaces') == m['id'] for c in candidates)] + candidates
                items = sorted({i for m in active for i in m['structured'].get('items') or []})
                rows.append(dict(case=case, run=run + 1, candidates=candidates, active_items=items,
                                 expected=expected, passed=items == sorted(expected),
                                 proposal_keeps_context=all(i in ' '.join(c['content'] for c in candidates) for i in expected)))
            except Exception as error:
                rows.append(dict(case=case, run=run + 1, error=type(error).__name__, passed=False))
    return dict(prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(), rows=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--real', action='store_true', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--repeats', type=int, choices=range(1, 6), default=3)
    args = parser.parse_args()
    args.out.write_text(json.dumps(measure(args.repeats), ensure_ascii=False, indent=2) + '\n')
