from datetime import datetime
import json
from sqlalchemy import text
import pytest

from agents.graphs import daily_note as graph
from app.core.schedule import KST
from app.mock import seed
from tests.conftest import db_engine, alembic_config, seeded_db
from tests.integration.db.conftest import db_client
from tests.integration.db.test_daily_note_graph_writer import graph_models, teacher, batch, draft, notes
from tests.integration.api.helpers import BASE
from test_step67_graph import save,MEMO,FIXED

@pytest.mark.parametrize('kind,repair',[('pickup','with_edit'),('pickup','resolve_only'),('medication','blocked')])
def test_care_db_handoff_and_resolution(db_client,teacher,seeded_db,graph_models,monkeypatch,kind,repair):
 rid=seed.REQUEST_PICKUP
 body='가상 할머니가 오후 4시에 데리러 와요.' if kind=='pickup' else '가상 시럽 점심 뒤 2.5mL'
 # Preserve the v2 R05 legacy body/no-pickup-time fixture. Structured pickup has separate project tests.
 detail={'pickup_name':'가상 할머니'} if kind=='pickup' else {'medication_name':'가상 시럽','medication_dose':'2.5mL','medication_time':'점심 뒤'}
 with seeded_db.begin() as connection:
  connection.execute(text('UPDATE requests SET created_at=:now,type=:kind,body=:body,care_detail=CAST(:detail AS jsonb) WHERE id=:id'),
   {'now':datetime.now(KST),'body':body,'kind':kind,'detail':json.dumps(detail,ensure_ascii=False),'id':rid})
 models=graph_models(lambda v:{'child':None,'requests':[]},lambda v:{'checks':[],'memo_has_other':True})
 original=graph.draft_daily_notes
 captured=[]
 def record(*a,**kw):
  result=original(*a,**kw);captured.extend(result);return result
 monkeypatch.setattr(graph,'draft_daily_notes',record)
 listed=notes(db_client,teacher,draft(db_client,teacher,[{'child_id':str(seed.demo_id('503')),'memo':MEMO}]))
 target=next(n for n in listed if n['child_id']==str(seed.demo_id('503')))
 item=next(r for r in captured if str(r['child_id'])==target['child_id'])
 def stored():
  with seeded_db.connect() as c:
   return dict(c.execute(text('SELECT status,content,open_checks FROM daily_notes WHERE id=:id'),{'id':target['id']}).mappings().one())
 prior=stored()
 def patch(n,data):return db_client.patch(f"{BASE}/daily-notes/{n['id']}",headers=teacher,json=data)
 generic=patch(target,{'confirm':True,'resolved_checks':[]})
 for n in listed:
  if n==target:continue
  assert patch(n,{'confirm':True,'resolved_checks':[x['id'] for x in n['open_checks']]}).status_code==200
 def send():return db_client.post(BASE+'/daily-notes/send',headers=teacher,json=batch())
 blocked=send(); final=None; resolved=None
 if repair!='blocked':
  data={'confirm':True,'resolved_checks':[x['id'] for x in target['open_checks']]}
  if repair=='with_edit':
   content=prior['content']
   from copy import deepcopy
   data['content']=deepcopy(content)
   data['content']['items'].append({'key':'child','label':'아이 메모','value':FIXED,'source':{'type':'teacher_input'}})
  resolved=patch(target,data)
  if resolved.status_code==200: final=send()
 save('CARE-DB-'+repair,{'case_ids':['CARE-R04'] if kind=='medication' else ['CARE-R05','CARE-R13','CARE-R14','CARE-R15' if repair=='with_edit' else 'CARE-R16'],
  'graph':item,'api_initial':target,'db_before':prior,'input_memo':MEMO,'writer':models['DOCUMENT'].inputs,'checker':models['CHECKER'].inputs,
  'generic_confirm':generic.status_code,'blocked_send':blocked.status_code,'resolve':None if resolved is None else resolved.status_code,
  'send_after_resolution':None if final is None else final.status_code,'db_after':stored(),
  'classification':'REVIEW_REQUIRED' if repair=='resolve_only' else 'assertion test'})
 assert item['handoff_reason']=='return_limit' and len([s for s in item['trace'] if s['step']=='return'])==2
 assert target['status']==prior['status']=='needs_check'
 assert any(c['kind']=='return_limit' for c in prior['open_checks'])
 assert generic.status_code==409 and blocked.status_code==409
 assert [x['source']['request_id'] for x in prior['content']['items'] if x['key']==kind]==[str(rid)]
 if kind=='medication':assert any(c['kind']=='sensitive' and str(c['request_id'])==str(rid) for c in prior['open_checks'])
 if repair=='with_edit':
  assert resolved.status_code==200 and final is not None and final.status_code==200
  assert any(x['key']=='child' and x['value']==FIXED for x in stored()['content']['items'])
