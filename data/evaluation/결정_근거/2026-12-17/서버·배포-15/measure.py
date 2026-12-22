"""[TEST] 저장된 실제 문서 벡터 원본을 JSON 값까지 확인해요."""
import json,os
from pathlib import Path
wt=Path(os.environ['MEASURE_WT']);out=Path(os.environ.get('EVIDENCE_OUT',Path(__file__).parent))
files=list((wt/'data/evaluation').rglob('*.json'))+list((wt/'data/fixtures').rglob('*.json'))
found=[];failed=[]
def walk(value,path):
 if isinstance(value,list):
  if len(value)==1024 and all(isinstance(x,(int,float)) for x in value):found.append(path);return
  for i,v in enumerate(value):walk(v,f'{path}[{i}]')
 elif isinstance(value,dict):
  for k,v in value.items():walk(v,path+'/'+str(k))
for file in files:
 try:walk(json.loads(file.read_text()),str(file.relative_to(wt)))
 except (ValueError,UnicodeDecodeError) as e:failed.append(dict(file=str(file.relative_to(wt)),error=type(e).__name__))
result=dict(commit='ad2958df',classification='판단만',json_files_inspected=len(files),json_parse_errors=failed,arrays_1024=found,
 inspected=['data/evaluation/**/*.json','data/fixtures/**/*.json','Docs/Step2/DB_스키마_설계서.md:1153-1169','db/seeds/README.md:35-41'],
 not_measured=['실제 문서 벡터의 정확 정렬과 HNSW 상위 5건 일치율','동일 문서·반 범위에서의 검색 시간'],
 summary={'real_document_vector_arrays_found':len(found),'past_result':'설계 문서의 가상 무작위 벡터는 실제 문서 정답률을 보장하지 않아요.'},model_calls=0)
(out/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print('[TEST] vector inventory',len(files),'json files,',len(found),'arrays,',len(failed),'parse errors')
