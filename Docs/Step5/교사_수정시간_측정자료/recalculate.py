"""[TEST] 보관한 가상 기록·동일 함수로 수정량을 다시 계산한다. DB·외부 호출 없음."""
import ast
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import statistics
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
source = (HERE / 'log_policy_306b0363.py').read_text()
result = json.loads((HERE / 'result.json').read_text())
assert hashlib.sha256(source.encode()).hexdigest() == result['metric_sha256']
functions = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
             and node.name in {'_text', '_distance', 'edit_metrics'}]
assert len(functions) == 3
namespace = {'json': json}
exec(compile(ast.Module(body=functions, type_ignores=[]), '306b0363_functions', 'exec'), namespace)
raw = json.loads((HERE / 'raw_notes.json').read_text())
saved = json.loads((HERE / 'note_metrics.json').read_text())
assert len(raw) == len(saved) == 20
assert len({n['input_id'] for n in raw}) == len({n['org_id'] for n in raw}) == 1
saved_by_id = {n['note_id']: n for n in saved}
recomputed = []
for row in raw:
    times = [datetime.fromisoformat(row[key]) if row[key] else None
             for key in ('drafted_at', 'confirmed_at', 'sent_at')]
    metrics = namespace['edit_metrics'](row['ai_original'], row['content'], *times)
    assert row['status'] == 'sent'
    for key, value in metrics.items():
        assert saved_by_id[row['id']][key] == value, (row['id'], key)
    recomputed.append(metrics)
totals = result['totals']
assert totals['notes'] == len(raw)
assert totals['changed'] == sum(not r['unchanged'] for r in recomputed) == 1
assert totals['unchanged'] == sum(r['unchanged'] for r in recomputed) == 19
for total_key, raw_key in [('edit_events', 'edit_events'), ('confirm_events', 'confirm_events'),
                           ('send_events', 'send_events'),
                           ('native_edit_metrics_events', 'native_edit_metrics_events')]:
    assert totals[total_key] == sum(r[raw_key] for r in raw)
for key in ('ai_chars', 'final_chars', 'edit_distance'):
    assert totals[key] == sum(r[key] for r in recomputed)
assert len(result['groups']) == 1
group = result['groups'][0]
assert group['count'] == 20
for row in raw:
    sent_day = datetime.fromisoformat(row['sent_at']).astimezone(ZoneInfo('Asia/Seoul')).date()
    assert (sent_day - timedelta(days=sent_day.weekday())).isoformat() == group['week']
    assert row['confirmed_by'] == group['teacher_id']
    assert row['classroom_id'] == group['classroom_id']
assert group['feature'] == 'daily_note'
assert Decimal(group['avg_edit_distance']) == Decimal(totals['edit_distance']) / 20
assert abs(group['avg_edit_ratio'] - statistics.mean(r['edit_ratio'] for r in recomputed)) < 1e-15
assert Decimal(group['unchanged_rate']) == Decimal(totals['unchanged']) / 20
for key in ('seconds_draft_to_confirm', 'seconds_confirm_to_send'):
    assert group['median_' + key] == statistics.median(r[key] for r in recomputed)
assert result['human_participants'] == result['model_calls'] == 0
print('[TEST] frozen_source_sha256_matches=true; raw_scope=one_input,one_org,20_sent_notes')
print('[TEST] individual_metrics=20/20_equal; aggregate_values=all_equal; changed=1; unchanged=19')
print('[TEST] edit/confirm/send_events=1/20/20; native_edit_metrics_events=0; human/model=0/0')
