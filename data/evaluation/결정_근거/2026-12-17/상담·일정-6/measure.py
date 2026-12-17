import hashlib, json, os, subprocess, time, unicodedata
from pathlib import Path
from statistics import mean
from tools.eval_compare import env
env.configure()
from agents import consultations as api

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFC', text) if c.isalnum())

def distance(a,b):
    # 편집 거리가 같으면 삭제가 적은 정렬, 그 다음 삽입이 적은 정렬을 써요.
    prev=[(j,0,j) for j in range(len(b)+1)]
    for i,x in enumerate(a,1):
        row=[(i,i,0)]
        for j,y in enumerate(b,1):
            t,d,h=prev[j-1]
            u,e,k=prev[j]
            v,f,l=row[-1]
            row.append(min((t+(x!=y),d,h),(u+1,e+1,k),(v+1,f,l+1)))
        prev=row
    return prev[-1]

models=['gpt-4o-mini-transcribe','gpt-4o-transcribe']
rates=[0.003,0.006]
out=Path(__file__).with_name('results.json')
assert os.environ.get('OPENAI_API_KEY')
assert distance('가나다','가다')==(1,1,0)
assert distance('가나다','가다라')==(2,0,0)
data=dict(commit='ad2958df',models=models,usd_per_minute=rates,files=[],calls=[])
for name in ('consult-01','consult-02'):
    path=api.FIXTURES/(name+'.mp3')
    s=api.registered(path.read_bytes())
    assert s and s['id']==name
    seconds=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
                                            '-of','csv=p=0',str(path)]))
    ref=normalize(''.join(line for _,line in s['lines']))
    data['files'].append(dict(name=name,sha256=s['sha256'],seconds=seconds,chars=len(ref)))
    for n in range(5):
        for i in ((0,1) if (n+len(data['files']))%2 else (1,0)):
            os.environ['LLM_MODEL_TRANSCRIBE']=models[i]
            rec=dict(name=name,run=n+1,model=i,estimated_usd=round(seconds*rates[i]/60,8))
            start=time.perf_counter()
            try:
                answer=api.transcribe(path,stub=False)
            except Exception as exc:
                rec.update(error=type(exc).__name__,status=getattr(exc,'status_code',None))
            finally:
                rec['elapsed_s']=round(time.perf_counter()-start,4)
            if 'error' not in rec:
                result=normalize(answer)
                t,d,h=distance(ref,result)
                rec.update(chars=len(result),deleted=d,inserted=h,substituted=t-d-h,edits=t,
                           normalized_sha256=hashlib.sha256(result.encode()).hexdigest())
            data['calls'].append(rec)
            out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
            print('[TEST]',name,n+1,i,rec.get('error','ok'),rec.get('status'),rec['elapsed_s'],flush=True)
            if rec.get('status') in (401,403,429): raise SystemExit('[TEST] 접근 또는 한도 확인 필요')
data['summary']=[]
for i in range(2):
    for name in ['consult-01','consult-02','all']:
        rr=[r for r in data['calls'] if r['model']==i and name in ('all',r['name'])]
        good=[r for r in rr if 'error' not in r]
        data['summary'].append(dict(model=i,name=name,attempts=len(rr),ok=len(good),
            mean_s=round(mean(r['elapsed_s'] for r in rr),4),
            estimated_usd=round(sum(r['estimated_usd'] for r in rr),8),
            **{k:sum(r[k] for r in good) for k in ['deleted','inserted','substituted','edits']}))
out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
