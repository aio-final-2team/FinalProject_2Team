"""운영 채점·사람 검수·가상 표본 일치율. 레포 루트에서 python -m tools.insights.online_judge_ins2."""
import argparse
import json
import os
from pathlib import Path

from agents.llm import OpenAIModel
from app.core import online_judge as judge
from app.core.users import get_user


def reference_samples():
    from tools.eval_answer_checker_evidence import cases
    reference = 'data/evaluation/answer_checker/2026-11-30_evidence_types.json'
    samples = [dict(id=row['id'], feature='reply',
                    input=dict(note_date='2026-11-30', question=row['question'], evidence=[row['chunk']]),
                    output=row['draft'], expected_usable=row['expected_pass'], reference=reference)
               for row in cases()]
    # 같은 관찰 사실 보존 규칙을 알림장·상담 요약에도 적용한 파생 가상 표본이다.
    for feature in ('daily_note', 'consultation_note'):
        for sample in samples[3:5]:
            samples.append(dict(sample, id=feature+':'+sample['id'], feature=feature))
    return samples


def calibrate(samples, *, model=None, limit=30):
    if type(limit) is not int or not 1 <= limit <= 30 or len(samples) > limit:
        raise ValueError('모델 호출 계획은 1~30건 이내여야 해요')
    if not samples or any(type(row.get('expected_usable')) is not bool for row in samples):
        raise ValueError('가상 표본마다 명시적인 기준 판정이 필요해요')
    rows = []
    # 전송 재시도도 꺼서 실패를 포함해 표본당 HTTP 호출 한 번만 한다.
    model = model or OpenAIModel('QUALITY', retry_delays=())
    for sample in samples:
        result = dict(id=sample['id'], feature=sample['feature'], expected_usable=sample['expected_usable'],
                      reference=sample.get('reference'))
        try:
            criteria = judge.evaluate(sample['feature'], sample['input'], sample['output'], model=model)
            value = judge.score(criteria)
            result.update(score=value, criteria=criteria, predicted_usable=value >= judge.THRESHOLD,
                          agrees=(value >= judge.THRESHOLD) == sample['expected_usable'])
        except Exception as error:
            result.update(error_type=type(error).__name__, agrees=False)
        rows.append(result)
    valid = [r for r in rows if 'score' in r]
    return dict(rubric_version=judge.VERSION, judge_model=model.name, planned_calls=len(rows),
                completed=len(valid), agreement=sum(r['agrees'] for r in rows)/len(rows),
                threshold=judge.THRESHOLD, synthetic_only=True, rows=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('sweep')
    r = sub.add_parser('review')
    r.add_argument('--user-id', required=True)
    lab = sub.add_parser('label')
    lab.add_argument('--user-id', required=True)
    lab.add_argument('--eval-id', required=True)
    lab.add_argument('--label', choices=['usable', 'needs_edit', 'unsafe'], required=True)
    lab.add_argument('--note', default='', help='기록에는 글자 수만 저장해요')
    cal = sub.add_parser('calibrate')
    cal.add_argument('--samples', type=Path, help='없으면 레포의 가상 근거 판정 표본을 써요')
    cal.add_argument('--out', required=True, type=Path)
    cal.add_argument('--limit', type=int, choices=range(1,31), default=30)
    a = p.parse_args()
    if a.command == 'calibrate':
        if not os.getenv('OPENAI_API_KEY'):
            p.error('OPENAI_API_KEY가 필요해요')
        result = calibrate(json.loads(a.samples.read_text()) if a.samples else reference_samples(), limit=a.limit)
        a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    elif a.command == 'sweep':
        result = dict(scored=judge.sweep())
    else:
        user = get_user(a.user_id)
        if user is None:
            p.error('활성 원장 계정 ID가 필요해요')
        result = judge.review(user) if a.command == 'review' else dict(updated=judge.label(user, a.eval_id, a.label, a.note))
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
