"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from datetime import date,timedelta
from unittest.mock import patch
from app.modules.documents import public_sources as ps
from app.modules.documents.tools import RequestToolbox
from tools.public_apis import common

def test_measure():
    today=date(2026,12,17); box=RequestToolbox(dict(type='inquiry',child_id=None,created_at=None))
    dates=[]
    for delta in (-1,0,3,4):
        try:box._day({'date':str(today+timedelta(days=delta))},today,today+timedelta(days=ps.FORECAST_DAYS));allowed=True
        except ValueError:allowed=False
        dates.append(dict(delta=delta,allowed=allowed))
    rows=[]
    for length in (100,200,400):
        kept=0
        for pos in (90,190,390):
            for i in range(10):
                content='가'*pos+'필수조건'+'나'*30
                fetched=dict(topic=dict(law_name='[TEST] 가상 조문',article='1조'),data=dict(text=content,source_url='https://example.invalid/test',fetched_at='2026-12-17'))
                with patch.object(ps,'QUOTE_LENGTH',length),patch.object(ps,'store_public',return_value=1):
                    quote=ps.law_evidence(None,None,'x',fetched=fetched)['quote']
                kept+='필수조건' in quote
        rows.append(dict(quote_length=length,kept=kept,total=30))
    args=[]
    def opener(url,timeout):args.append(timeout);raise TimeoutError('[TEST] 지연')
    try:common.fetch_json('https://example.invalid/test','[TEST]',opener)
    except common.PublicApiError as e:error=dict(code=e.code,transport=e.transport.__name__)
    assert [r['kept'] for r in rows]==[10,20,30] and args==[10]
    save(dict(strength='측정(가상 분포)',dates=dates,cases=rows,timeout_arguments=args,error=error,external_calls=0))
