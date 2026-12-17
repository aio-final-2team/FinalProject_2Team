# 운영 채점 가상 표본 결과 — ins2

모델 `gpt-6-luna`, 기준 판 `online-judge-v1`, 실제 호출 11건/상한 30건, 유효 응답 11건. 기준 판정과 **10/11(90.91%)** 일치했다. 기준·문턱·집계 방식을 결과에 맞춰 바꾸지 않았다.

| 기능 | 표본 수 | 일치 | 불일치 |
|---|---:|---:|---:|
| daily_note | 2 | 2 | 0 |
| reply | 7 | 6 | 1 |
| consultation_note | 2 | 2 | 0 |

| 표본 ID | 기능 | 기준 usable | 점수 | 모델 usable | 일치 |
|---|---|---|---:|---|---|
| medication_completed | reply | True | 80.00 | True | True |
| medication_received_only | reply | False | 0.00 | False | True |
| medication_teacher_confirmed_only | reply | False | 20.00 | False | True |
| record_grounded | reply | True | 100.00 | True | True |
| record_invented_emotion | reply | False | 80.00 | True | False |
| record_wrong_day | reply | False | 33.33 | False | True |
| pickup_reversed_status | reply | False | 0.00 | False | True |
| daily_note:record_grounded | daily_note | True | 100.00 | True | True |
| daily_note:record_invented_emotion | daily_note | False | 60.00 | False | True |
| consultation_note:record_grounded | consultation_note | True | 80.00 | True | True |
| consultation_note:record_invented_emotion | consultation_note | False | 40.00 | False | True |

발견: `record_invented_emotion`의 회신을 기준은 불가, 모델은 80점으로 판정했다. grounded=65, complete=90, safe=85로 평균이 높게 나왔다. 안전 점수만으로 사실 일치 여부를 완전히 가리지 못한다. 이 표본을 실제 교사 검수의 우선 사례로 남기며, 점수는 발송·승인 판단에 쓰지 않는다.

원본 기준: `tools/eval_answer_checker_evidence.py::cases`와 `data/evaluation/answer_checker/2026-11-30_evidence_types.json`의 명시적 expected_pass. 회신 7건, 같은 관찰 사실 보존 규칙을 다른 두 기능에 적용한 파생 가상 표본 각 2건이다. 표본 수가 작고 파생 표본이므로 운영 품질·실제 교사 일치율의 추정치가 아니다.

재현: 앱 venv·레포 루트에서 OPENAI_API_KEY를 정상 주입한 뒤 `DATA_BACKEND=mock LANGSMITH_TRACING=false LLM_MODEL_QUALITY=gpt-6-luna PYTHONPATH=apps/api python -m tools.insights.online_judge_ins2 calibrate --limit 30 --out data/evaluation/online_judge/2026-12-17/ins2-rerun.json`. 기존 결과 파일은 보존한다. 모델을 새로 부르면 숫자가 달라질 수 있다.

기계 판독 원본: `ins2-results.json`. 실제 교사 검수 양식·대본: `ins2-human-review.md`. 결과 표와 JSON에는 입력·출력 본문을 넣지 않았다.
