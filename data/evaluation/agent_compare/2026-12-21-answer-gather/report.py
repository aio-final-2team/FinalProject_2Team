"""3회 반복 원본·수동 사실 판정 집계로 보고서와 PR 절을 출력한다."""
import json,sys
from pathlib import Path
F=Path(__file__).resolve().parent
s=json.loads((F/'summary.json').read_text()); j=json.loads((F/'judgments.json').read_text())['readings']
def num(x): return f'{x:.3f}'.rstrip('0').rstrip('.')
def stat(g,k,reverse=False):
 d=s['groups'][g][k]
 return f"{num(27-d['mean'] if reverse else d['mean'])} ({num(27-d['max'] if reverse else d['min'])}~{num(27-d['min'] if reverse else d['max'])})/27"
within=[p['answer_core_same'] for p in s['comparisons'] if p['group']!='판 사이']
cross=[p['answer_core_same'] for p in s['comparisons'] if p['group']=='판 사이']
conclusion=f"같은 판끼리 흔들림 {num(27-sum(within)/len(within))}/27 대 판 사이 차이 {num(27-sum(cross)/len(cross))}/27 (평균, 범위는 각각 {27-max(within)}~{27-min(within)}/27, {27-max(cross)}~{27-min(cross)}/27)"
table=['| 비교 | 쌍 수 | 답 핵심 그대로(평균, 최소~최대)/27 | 근거 ID 같음 | 상태 같음 |','| --- | ---: | ---: | ---: | ---: |']
for g in s['groups']:table.append(f"| {g} | {s['groups'][g]['pairs']} | {stat(g,'answer_core_same')} | {stat(g,'evidence_same')} | {stat(g,'flags_same')} |")
situations=['| 상황 | 전 1회 | 전 2회 | 전 3회 | 후 1회 | 후 2회 | 후 3회 |','| --- | --- | --- | --- | --- | --- | --- |']
for k in ['Q01','Q07','Q10','menu-today','menu-tomorrow','menu-date']:
 situations.append('| '+k+' | '+' | '.join(j[k]['runs'][n]['outcome'] for n in ['before','before_2','before_3','after','after_2','after_3'])+' |')
times=['| 지표 | 전 | 후 |','| --- | ---: | ---: |']
for k,label in [('answer_runs','답변 담당 호출 합계'),('p50','답변 담당 p50(초)'),('p90','답변 담당 p90(초)')]: times.append(f"| {label} | {s['metrics']['before'][k]} | {s['metrics']['after'][k]} |")
for group,label in [('all','전체'),('gather','자료 찾는 AI')]:
 for key,name in [('calls','모델 호출'),('prompt_tokens','입력 토큰'),('completion_tokens','출력 토큰'),('total_tokens','합계 토큰'),('missing_usage','사용량 누락')]:
  times.append(f"| {label} {name}(회차 평균) | {num(s['metrics']['before']['average'][group][key])} | {num(s['metrics']['after']['average'][group][key])} |")
q18='Q18은 측정 장치의 시계 불일치 탓이에요. `apps/api/app/modules/documents/documents.py:19`의 실제 날짜(12월 21일)와 고정 업무 날짜(12월 9일)가 달라 `documents_check1`에 걸렸고, 실제 API 접수 → A 답변 격리 시험은 SQL 오류 없이 통과했어요.'
counts='Q01 수시 상담 안내는 전 3회 중 2회, 후 3회 중 0회예요. Q07 반납 확인은 전 3회 중 3회, 후 3회 중 2회예요. Q10 실제 실험을 확인한 답은 전 3회 중 0회, 후 3회 중 1회예요.'
stable='같은 판 안에서는 안정적이고 판 사이 9쌍에서 모두 달라지는 상황은 '+('·'.join(s['stable_cross_only']) if s['stable_cross_only'] else '없음')+'이에요.'
common=[f'**{conclusion}**','',*table,'',*situations,'',counts,'',stable,'',*times,'',q18]
if len(sys.argv)>1:
 p=Path(sys.argv[1]);p.parent.mkdir(parents=True,exist_ok=True);p.write_text('\n'.join(common)+'\n')
lines=[f'**{conclusion}**','','## 1. 측정 결과','',*table,'',*situations,'',counts,'',q18,'',stable,'','## 2. 시간과 모델 사용량','',*times,'',
'시간은 3회 전체의 실제 inquiry 답변 담당 호출을 합친 선형 보간 p50·p90이에요. 미호출 상황에 0초를 넣지 않아요. 호출·토큰은 27개 전체의 회차당 평균이며, 자료 찾는 AI는 GATHER 호출만 따로 셌어요. 평균은 소수 셋째 자리까지 표시했고 원래 정수 합계는 summary.json에 있어요.','',
'## 3. 조건과 판정','',
'전 `f4f68021`, 후 `9674e8b0`를 같은 27개 상황으로 각각 3회 실행했어요. 기존 문의 24개와 식단 질문 3개예요. 모델 요청·응답은 모두 `gpt-6-luna`이며 `AGENT_DESIGN=a`, `ANSWER_GATHER=agent`, `ANSWER_WRITER=graph`예요. 같은 동결 템플릿에서 상황마다 독립 DB를 복원했어요. 문서 조각 214개, 활성 식단 조각 14개, 12월 4주 식단 조각 ID 67이 같아요. 식단 질문 시각은 2026-12-21 14:00 KST이고 기존 상황은 원래 시각·원문·기대값을 유지했어요.',
'근거 ID는 최종 reply_draft의 문서·개인 근거 ID 합집합이에요. 상태는 사건별 no_evidence 및 보류 코드 집합이에요. 카드의 문장 원문을 직접 대조하고 인사말·말끝·같은 사실의 반복을 제외했어요. judgments.json의 readings는 회차별 핵심 사실과 판정 메모이고 pairs는 15쌍 × 27개의 비교예요. 답 핵심 그대로는 사실 같음과 상태 같음을 함께 만족한 건수예요. 흔들림·판 사이 차이는 각각 27에서 답 핵심 그대로를 뺀 건수이며, 첫 줄의 같은 판끼리 평균은 전·후 6쌍 전체 평균이에요. 근거 ID가 달라도 핵심 사실과 상태가 같으면 답 핵심 그대로예요.',
'1회 원본 before.jsonl·after.jsonl을 유지하고 2·3회 원본을 추가했어요. 오류 항목도 분모·시간·사용량에서 제외하지 않았어요. Q18의 IntegrityError 발생 회차에서 두 번째 사건의 정상 답변 품질은 BLOCKED예요. 3회 비교는 관측된 흔들림과 판 사이 차이를 나눈 기술 통계이며 인과 효과 추정은 아니에요.','',
'## 4. Q18 오류 근거','',
'오류 표·제약은 `documents.documents_check1`이며 조건은 `effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from`예요(`apps/api/migrations/sql/0001_initial.sql:187`). 예보 저장에서 effective_from=2026-12-21, effective_to=2026-12-09가 전달돼요. 사건별 DB 복원 후 첫 예보 INSERT에서 발생해요. 중복 키·같은 사건 재생 충돌은 아니에요.',
'호출 경로는 `apps/api/app/modules/documents/reply_service.py:215` → `_candidates`의 `reply_service.py:144` → `ports.py:98` → `documents.py:19`의 날짜 설정 → `documents.py:20`의 INSERT예요. 원본의 draft_answer 도구 오류와 추가 SQL 오류 추적 스택을 대조했어요. `tools/eval_compare/real.py:403`~407은 업무 시계만 고정하고 documents 모듈의 datetime은 고정하지 않아요.',
'같은 두 문의 원문을 보호자 POST /api/v1/requests로 접수하고 entry.run_source로 A 처리를 실행한 격리 DB 시험은 1 passed예요. 업무 시계·자료 저장 시계는 제품 기본값을 썼고 예보 응답만 같은 시험 자료로 대체했어요. 두 번째 문의 답은 15시 비, 16시 귀가보다 1시간 전, 최대 강수확률 60%였고 보류·SQL 오류는 없었어요. 이 시험은 실제 기상 API 연동 시험은 아니에요. 제품 코드는 고치지 않았어요.','',
'## 5. 회차별 상세','', '| 판·회차 | 상황 | 답변 담당 호출 | p50(초) | p90(초) | 전체 호출 | 전체 토큰 | GATHER 호출 | GATHER 토큰 |','| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
for v in ['before','after']:
 for n,m in s['metrics'][v]['per_run'].items():lines.append(f"| {n} | {m['cases']} | {m['answer_runs']} | {m['p50']} | {m['p90']} | {m['all']['calls']} | {m['all']['total_tokens']} | {m['gather']['calls']} | {m['gather']['total_tokens']} |")
lines+=['','## 6. 15쌍 원수치','','| 비교 | 답 핵심 그대로 | 근거 ID 같음 | 상태 같음 |','| --- | ---: | ---: | ---: |']
for p in s['comparisons']:lines.append(f"| {p['left']} ↔ {p['right']} | {p['answer_core_same']}/27 | {p['evidence_same']}/27 | {p['flags_same']}/27 |")
lines+=['','## 7. 원본 실행 오류','']
for n,errors in s['errors'].items():
 lines.append('- '+n+': '+('; '.join(e['case_id']+'/'+str(e['event'])+' '+','.join(e['failures']) for e in errors) if errors else '기록된 실행 오류 없음')+'이에요.')
(F/'REPORT.md').write_text('\n'.join(lines)+'\n')
print('[TEST] 3회 보고서 생성 완료')
