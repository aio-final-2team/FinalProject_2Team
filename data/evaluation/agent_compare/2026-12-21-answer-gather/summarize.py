"""원본과 수동 사실 대조 판정을 합쳐 전후 표를 만든다."""
import json
from pathlib import Path

F = Path(__file__).resolve().parent

def load(name):
    return [json.loads(line) for line in (F/'raw'/f'{name}.jsonl').read_text().splitlines()]

def evidence(row):
    refs = []
    for s in row['steps']:
        for c in s.get('cards', []):
            if c['kind'] != 'reply_draft': continue
            for e in c['draft'].get('evidence', []):
                for key in ('chunk_id','note_id','record_id','care_request_id','request_id'):
                    if e.get(key) is not None: refs.append(f'{key}:{e[key]}')
    return sorted(set(refs))

def flags(row):
    return [dict(event=s['event_id'], no_evidence=sorted({c['draft'].get('no_evidence') for c in s.get('cards', []) if c['kind']=='reply_draft'}, key=str),
                 holds=sorted(set(h['code'] for h in s.get('holds', [])))) for s in row['steps']]

def metrics(rows):
    calls=[c for r in rows for s in r['steps'] for c in s.get('calls', [])]
    times=[a['seconds'] for r in rows for a in r['answer_runs'] if a['work_type']=='inquiry']
    def usage(calls):
        return dict(calls=len(calls),prompt_tokens=sum((c.get('usage') or {}).get('prompt_tokens',0) for c in calls),
                    completion_tokens=sum((c.get('usage') or {}).get('completion_tokens',0) for c in calls),
                    total_tokens=sum((c.get('usage') or {}).get('total_tokens',0) for c in calls),
                    missing_usage=sum(c.get('usage') is None for c in calls))
    def percentile(p):
        t=sorted(times); x=(len(t)-1)*p; a=int(x); b=min(a+1,len(t)-1)
        return round(t[a]+(t[b]-t[a])*(x-a),3) if t else None
    return dict(cases=len(rows),answer_runs=len(times),p50=percentile(.5),p90=percentile(.9),
                all=usage(calls),gather=usage([c for c in calls if c['role']=='GATHER']))

if __name__ == '__main__':
    import itertools, hashlib, statistics
    names=['before','before_2','before_3','after','after_2','after_3']
    runs={n:[json.loads(l) for l in (F/'raw'/f'{n}.jsonl').read_text().splitlines()] for n in names}
    manual=json.loads((F/'judgments.json').read_text())['readings']
    keys=[c['id'] for c in json.loads((F/'cases.json').read_text())]
    assert all([r['case_id'] for r in rows]==keys for rows in runs.values())
    for n,rows in runs.items():
        for index,row in enumerate(rows,1):
            reading=manual[row['case_id']]['runs'][n]
            reading.update(source=f'raw/{n}.jsonl:{index}',evidence=evidence(row),state=flags(row))
    comparisons=[];groups={}
    for label,pairs in [('전 같은 판',list(itertools.combinations(names[:3],2))),('후 같은 판',list(itertools.combinations(names[3:],2))),('판 사이',list(itertools.product(names[:3],names[3:])))]:
     totals=[]
     for x,y in pairs:
      cases=[]
      for a,b in zip(runs[x],runs[y]):
       k=a['case_id']; facts=manual[k]['runs'][x]['facts']==manual[k]['runs'][y]['facts']
       cases.append(dict(case_id=k,facts_same=facts,evidence_same=evidence(a)==evidence(b),flags_same=flags(a)==flags(b),answer_core_same=facts and flags(a)==flags(b)))
      t={metric:sum(c[metric] for c in cases) for metric in ['facts_same','evidence_same','flags_same','answer_core_same']}
      comparisons.append(dict(group=label,left=x,right=y,**t,cases=cases)); totals.append(t)
     groups[label]={metric:dict(mean=statistics.mean(t[metric] for t in totals),min=min(t[metric] for t in totals),max=max(t[metric] for t in totals)) for metric in totals[0]}
     groups[label]['pairs']=len(pairs)
    combined={}
    for v in ['before','after']:
     rows=[r for n,rr in runs.items() if n.startswith(v) for r in rr]
     combined[v]=metrics(rows)
     combined[v]['per_run']={n:metrics(rr) for n,rr in runs.items() if n.startswith(v)}
     combined[v]['average']={g:{m:combined[v][g][m]/3 for m in combined[v][g]} for g in ['all','gather']}
    stable=[]
    for k in keys:
     within=[c for p in comparisons if p['group']!='판 사이' for c in p['cases'] if c['case_id']==k]
     cross=[c for p in comparisons if p['group']=='판 사이' for c in p['cases'] if c['case_id']==k]
     if all(c['answer_core_same'] for c in within) and all(not c['answer_core_same'] for c in cross):stable.append(k)
    errors={n:[dict(case_id=r['case_id'],event=step.get('event_id'),failures=step['failures']) for r in rows for step in r['steps'] if step.get('failures')] for n,rows in runs.items()}
    for v in ['before','after']:
        times=[a['seconds'] for n,rows in runs.items() if n.startswith(v) for r in rows for a in r['answer_runs'] if a['work_type']=='inquiry']
        assert combined[v]['p50']==round(statistics.median(times),3)
        assert combined[v]['p90']==round(statistics.quantiles(times,n=10,method='inclusive')[8],3)
    summary=dict(errors=errors,repetitions=3,cases_per_run=27,groups=groups,metrics=combined,stable_cross_only=stable,comparisons=comparisons)
    (F/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    (F/'judgments.json').write_text(json.dumps(dict(criteria='reply_draft 원문 직접 대조. 인사말·말끝·반복은 제외하고 핵심 사실을 정규화해요. 답 핵심 그대로는 사실 같음과 사건별 no_evidence/보류 코드 집합 같음의 교집합이에요.',readings=manual,pairs=comparisons),ensure_ascii=False,indent=2)+'\n')
    verification=dict(raw={n:dict(rows=len(rr),sha256=hashlib.sha256((F/'raw'/f'{n}.jsonl').read_bytes()).hexdigest()) for n,rr in runs.items()},models={},usage={})
    for n,rr in runs.items():
     calls=[c for r in rr for s in r['steps'] for c in s.get('calls',[])]
     assert all(c['requested_model']=='gpt-6-luna' and c.get('returned_model')=='gpt-6-luna' for c in calls)
     assert all(c.get('usage') for c in calls)
     for r in rr:
      cs=[c for s in r['steps'] for c in s.get('calls',[])]
      for m in ['prompt_tokens','completion_tokens','total_tokens']:assert sum(c['usage'][m] for c in cs)==r['totals'][m]
     assert all(r['rep']==(int(n[-1]) if n[-1].isdigit() else 1) for r in rr)
     verification['models'][n]=list(sorted(set(c['returned_model'] for c in calls)))
     verification['usage'][n]=metrics(rr)
    (F/'verification.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2)+'\n')
    print('[TEST] 집계·원본·모델·사용량 검증 완료',json.dumps(groups,ensure_ascii=False))
