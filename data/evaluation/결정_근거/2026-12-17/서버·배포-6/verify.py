"""[TEST] 남은 큐 측정 원본의 시각·건수로 요약 숫자를 다시 계산해요."""
import json
from math import ceil
from pathlib import Path
from statistics import median

folder = Path(__file__).resolve().parent
data = json.loads((folder/'results.json').read_text())
assert data['commit'] == 'ad2958df'
assert len(data['batches']) == 10
summary = {}
record_count = 0
for mode in ('shared', 'dedicated'):
    batches = [batch for batch in data['batches'] if batch['mode'] == mode]
    assert [batch['repeat'] for batch in batches] == list(range(1, 6))
    for batch in batches:
        assert len(batch['records']) == 20
        for queue, expected in (('default', 16), ('notes', 4)):
            records = [row for row in batch['records'].values() if row['queue'] == queue]
            assert len(records) == expected
            for row in records:
                assert len(row['starts']) == len(row['ends']) == 1
                assert row['sent'] <= row['starts'][0] <= row['ends'][0]
            waits = sorted(round((row['starts'][0]-row['sent'])/1e6, 3) for row in records)
            recalculated = dict(median_ms=round(median(waits), 3), p95_ms=waits[ceil(.95*len(waits))-1],
                                missing=0, duplicates=0)
            assert recalculated == batch['stats'][queue]
        record_count += len(batch['records'])
    summary[mode] = dict(elapsed_median_ms=median(batch['stats']['elapsed_ms'] for batch in batches))
    for queue in ('default', 'notes'):
        records = [row for batch in batches for row in batch['records'].values() if row['queue'] == queue]
        waits = sorted((row['starts'][0]-row['sent'])/1e6 for row in records)
        summary[mode][queue] = dict(count=len(records), median_ms=round(median(waits), 3),
                                  p95_ms=round(waits[ceil(.95*len(waits))-1], 3), missing=0, duplicates=0)
assert summary == data['summary']
out = dict(commit=data['commit'], batches=10, records=record_count, raw_summary_matches=True,
           reused_existing_results=True, simulated_task_durations_ms=data['task_ms'], summary=summary)
(folder/'validation.json').write_text(json.dumps(out, indent=2)+'\n')
print('[TEST] queue raw records verified:', record_count, 'summary equality:', summary == data['summary'])
