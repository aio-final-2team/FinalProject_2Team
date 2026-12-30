"""[TEST] 원본은 고치지 않고 다시 센다. python score.py DATA_DIR"""
import json
import sys
from pathlib import Path
D=Path(sys.argv[1])
BANK=json.loads((D/'cases.json').read_text())
CASES={c['id']:c for c in BANK['plan']}
def rows(name): return [json.loads(l) for l in (D/'raw'/name).read_text().splitlines()]
for name in ('before.jsonl','after.jsonl','prompt_before_original.jsonl','prompt_after_original.jsonl'):
 r=rows(name)
 assert len(r)==45 and all(sum(x['id']==i for x in r)==3 for i in CASES)
 for x in r:
  looks=[a for a in x['got']['look'] if a['what']=='consultation']
  found=None if x['got']['source']!='ai' else all(any(a['from']<=d<=a['to'] for a in looks) for d in CASES[x['id']]['want'])
  assert found is x['found'], (name,x['id'],x['turn'])
 for g in ('지난 상담','다가올 상담'):
  a=[x for x in r if x['group']==g]
  print('[TEST]',name,g,sum(x['found'] is True for x in a),'/',len(a),'rule',sum(x['found'] is None for x in a),'다시 물음',sum(bool(x['asked_again']) for x in a))
for v in ('before','after'):
 r=rows(f'prompt_{v}_holdout.jsonl')
 print('[TEST]',v,'새 문항',sum(x['ok'] for x in r),'/',len(r),'새 상담 부탁의 조회 오분류',sum(bool(x['got']['look']) for x in r if x['group']=='새 상담 부탁'))
# 첫 말의 found/ok는 이력 날짜용 필드이므로 쓰지 않는다. 고정한 expected.what/urgent와 goal의 날짜를 확인한다.
bank=json.loads((D/'새_문항/first.json').read_text())
fixed_days={'P1':('2026-12-21','2026-12-27'),'P4':('2026-12-27','2026-12-27'),'P5':('2026-12-27','2026-12-27'),'P9':('2026-12-27','2026-12-27'),'P12':('2026-12-24','2026-12-24'),'P19':('2026-12-27','2026-12-28'),'P23':('2026-12-21','2026-12-27'),'P25':('2026-12-23','2026-12-23'),'P27':('2026-12-22','2026-12-22')}
for v in ('before','after'):
 answers={x['id']:x['got'] for x in rows(f'prompt_{v}_first.jsonl')};wrong=[]
 for c in bank['cases']:
  p=answers[c['id']];e=c['expected'];want=e['what'];want=set(want if isinstance(want,list) else [want] if want else [])
  looks=p['look'];rem=p.get('remaining',[]);all_rows=looks+rem
  ok=p['source']=='ai' and (p['risk_level']=='urgent')==e['urgent']
  ok=ok and (not want or {x['what'] for x in all_rows}==want)
  if e['urgent']:ok=ok and bool(p['send']) and not looks
  if c['id'] in fixed_days:ok=ok and all((x['from'],x['to'])==fixed_days[c['id']] for x in looks) and bool(looks)
  if c['id']=='P14':ok=ok and looks==[dict(what='calendar',**{'from':'2026-12-28','to':'2027-01-27'})] and rem==[dict(what='calendar',**{'from':'2027-01-28','to':'2027-02-28'},reason='period')]
  if c['id']=='P15':ok=ok and looks==[dict(what='child_day',**{'from':'2026-11-28','to':'2026-12-28'})] and rem==[dict(what='child_day',**{'from':'2026-11-01','to':'2026-11-27'},reason='period')]
  if c['id']=='P17':ok=ok and not looks and rem==[dict(what='child_day',**{'from':'2025-06-01','to':'2025-06-30'},reason='expired')]
  if c['id']=='P20':ok=ok and not looks and rem==[dict(what='photos',**{'from':'2027-03-01','to':'2027-03-31'},reason='future')]
  if c['id']=='P21':ok=ok and looks==[dict(what='meal',**{'from':'2025-12-27','to':'2026-01-01'})] and rem==[dict(what='meal',**{'from':'2025-12-25','to':'2025-12-26'},reason='expired')]
  if c['id']=='P22':ok=ok and sorted((x['from'],x['to']) for x in looks)==[('2026-12-03','2026-12-03'),('2026-12-17','2026-12-17')]
  if c['id']=='P26':ok=ok and bool(looks)  # goal은 지난 사진 조회. 날짜 재질문만으로는 조회한 것이 아니다.
  if not ok:wrong.append(c['id'])
 print('[TEST]',v,'첫 말 종류·급함·명시된 날짜',29-len(wrong),'/29','실패',wrong)
