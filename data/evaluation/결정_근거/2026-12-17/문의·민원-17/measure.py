"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from app.modules.requests.supervisor import validate_proposal

def test_measure():
    rows=[]
    for group in ('notice','ask','mixed'):
        for i in range(20):
            body={'notice':f'[TEST] 여벌옷 {i}벌을 넣었어요.', 'ask':f'[TEST] 여벌옷 {i}벌을 확인해 주세요.', 'mixed':f'[TEST] 여벌옷 {i}벌을 넣었어요. 확인해 주세요.'}[group]
            proposal=[{},dict(intent='unknown'),dict(intent=[]),dict(intent=None)][i%4]
            got=validate_proposal('inquiry',body,proposal)['intent']
            needs=group!='notice'
            rows.append(dict(group=group,index=i,intent=got,missed=needs and got=='notice',extra=not needs and got=='ask',alternative_missed=needs,alternative_extra=False))
    summary={g:{k:sum(r[k] for r in rows if r['group']==g) for k in ('missed','extra','alternative_missed','alternative_extra')} for g in ('notice','ask','mixed')}
    valid_mixed=validate_proposal('inquiry','[TEST] 옷 넣었어요. 확인해 주세요.',dict(intent='notice'))['intent']
    non_inquiry={k:validate_proposal(k,'[TEST] 확인',dict(intent='notice'))['intent'] for k in ('consultation','complaint','medication','pickup')}
    assert sum(r['missed'] for r in rows)==0 and sum(r['extra'] for r in rows)==20
    assert valid_mixed=='notice' and set(non_inquiry.values())=={'ask'}
    save(dict(strength='측정(가상 분포)',cases=rows,summary=summary,valid_but_wrong_mixed=valid_mixed,non_inquiry=non_inquiry,model_calls=0))
