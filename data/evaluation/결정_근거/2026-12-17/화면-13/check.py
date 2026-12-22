"""[TEST] 화면 훅 결과와 서버 길이 검사를 대조해요. DB 연결은 없어요."""
import json
import os
from pathlib import Path

from pydantic import ValidationError
from app.api.schemas.daily_records import DailyRecordIn

dest=Path(os.environ['EVIDENCE_OUT'])/'화면-13'
data=json.loads((dest/'frontend.json').read_text())
cases=[]
for row in data['cases']:
    body='가'*(row['input_length']-1)+'끝'
    base=dict(child_id='00000000-0000-4000-8000-000000000001',note_date='2026-12-17')
    try:
        DailyRecordIn(**base,body=body)
        accepted=True;errors=[]
    except ValidationError as error:
        accepted=False;errors=[e['type'] for e in error.errors()]
    DailyRecordIn(**base,body=row['body'])
    cases.append(dict(input_length=len(body),direct_server_accepted=accepted,
                      errors=errors,hook_body_accepted=True))
assert [r['direct_server_accepted'] for r in cases]==[True,True,False]
data['server_schema_cases']=cases
(dest/'results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
print('[TEST] 관찰 기록 경계 499·500·501자와 합계 501자 확인 완료')
