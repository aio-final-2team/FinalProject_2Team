from pathlib import Path
import json, collections
p=Path(__file__).resolve().parent
raw=p/'provenance'
a=json.loads((raw/'data__evaluation__answer_checker__2026-11-30_evidence_types.json').read_text())
f=json.loads((raw/'data__evaluation__daily_note__runs__2026-11-30_12_checker_fixed.json').read_text())
r=json.loads((raw/'data__evaluation__risk__2026-12-01_fb028_risk_stages.json').read_text())
c=json.loads((raw/'Docs__Feedback__youngmin__FB-022-5_cases.json').read_text())
answer_plan={(condition,case,repeat) for condition in a['conditions'] for case in ['medication_completed','medication_received_only','record_grounded','record_invented_emotion','record_wrong_day','pickup_reversed_status'] for repeat in range(1,5)}
fixed_plan={(condition,case,slot) for condition in f['conditions'] for case in ['ND-01','ND-02','ND-18','ND-15'] for slot in range(1,9)}
risk_plan={(case['id'],repeat) for case in c['cases'] for repeat in range(1,4)}
data={'answer':{'calls':a['actual_calls'],'cap':a['max_calls'],'rows':len(a['results']),'missing':len(answer_plan-{(x['condition'],x['case'],x['repeat']) for x in a['results']})},'fixed':{'calls':f['calls'],'cap':f['max_calls'],'rows':len(f['results']),'missing':len(fixed_plan-{(x['condition'],x['case'],x['slot']) for x in f['results']}),'input_tokens':f['input_tokens'],'output_tokens':f['output_tokens']},'risk':{'calls_started':r['all_model_calls'],'calls_completed':r['usage']['completed_calls'],'cap':r['max_api_calls'],'rows':len(r['results']),'missing':len(risk_plan-{(x['id'],x['repeat']) for x in r['results']}),'stopped_at_limit':r['stopped_at_limit'],'input_tokens':r['input_tokens'],'output_tokens':r['output_tokens']}}
print('[TEST] '+json.dumps(data,ensure_ascii=False,sort_keys=True))
