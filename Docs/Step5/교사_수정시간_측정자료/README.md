# 가상 반 수정량·시각 차이 집계 원본

**가상 반 20명 API 자동 실행 자료예요. 실제 교사 시간은 측정하지 않았어요.** [원본 결과](./result.json)

| 조건 | 값·근거 |
| --- | --- |
| 제품 커밋 | `ad2958dfe0059d6ebeb67435fb1b72a22d733840` · result.json product_commit |
| 계산 정의 커밋 | `306b0363efd48f622c59ccac2c266f1916e950a2` · result.json metric_commit |
| 계산 정의 파일 SHA256 | `814d2f595be492a2e692d71d209c7e664511da5149f6f417f2f8decb00e02ea6` · log_policy.py 원본 전체 |
| 집계 작업본 SHA256 | `fc8bb111dc8c3c86612b5b198d6491e55e0be36a3bc21769264435a69df1fe0f` · [계약 부분](./집계_칸_근거.txt) · [커밋 d0ed29e9 원문과 동일](./insights_d0ed29e9.py) |
| 입력 | 기존 리허설의 가상 별빛반 20명, 2026-11-20 메모를 실행 당일 일과로 입력했어요. `tools/rehearse_daily_note.py:50-65` |
| 범위 | PostgreSQL 시험 포트 55433의 실행별 새 DB에서, 알림장 입력 한 건(`daily_notes.input_id`)·기관(`org_id`)으로 조회했어요. [조회 SQL](./extract.sql) |
| 계산 | 원본·최종 JSON 전체, 개별 칸 이름은 정의 그대로예요. [글별 값](./note_metrics.csv) |
| 집계 | 주·기능·교사·반별 평균·비율·시간 중앙값이에요. [SQL](./aggregate.sql) |
| 사람 대본 | 2026-11-16 자료이며 자동 실행의 11/20 자료와 구분해요. [문서](../교사_수정시간_실측.md) |

자료는 `ad2958df`를 띄운 시험 DB에서 가상 반 20명의 알림장을 API로 저장·수정·확인·발송해 만들었어요. [측정 결과](./result.json)

조회 SQL은 제품 표를 읽고, 집계 SQL은 같은 실행 DB 안의 임시 표 `edit_metrics_tmp`만 읽어요. 임시 표는 조회한 JSON에 정의 그대로 계산한 숫자를 담아요. 제품 표·원래 이력에 수정량 칸을 써 넣지 않았어요. [조회 SQL](./extract.sql) · [집계 SQL](./aggregate.sql)

계산은 별도 구현한 공식이 아니에요. 당시 실행 스크립트는 `306b0363`의 `apps/api/app/core/log_policy.py` 원문을 읽어 AST로 `_text`·`_distance`·`edit_metrics` 함수만 추출해 실행했어요. 위 SHA256은 그 원문 전체의 값이에요. 작성기는 `app.modules.daily_notes.stub_writer:write`로 고정하고 실제 모델 호출 함수는 호출 시 실패하도록 막았어요. [원문](./log_policy_306b0363.py) **(브랜치 `taewoong-mt-base` 커밋 `306b0363` 원문)** · [실행 결과의 metric_commit·metric_sha256·scope](./result.json)

이번 집계의 주(`week`)는 알림장 발송 시각(`sent_at`)의 한국 시각 월요일 날짜, 교사(`teacher_id`)는 `confirmed_by`예요. 운영 집계 소스는 이벤트의 `created_at`·`actor_id`를 사용하므로 집계 대상을 구분해요. [원본 20건](./raw_notes.json) · [글별 값](./note_metrics.json) · [운영 소스 55~73줄](./insights_d0ed29e9.py) **(브랜치 `taewoong-mt-ins` 커밋 `d0ed29e9` 원문)**

아래 명령은 기존 원본 20건과 보관한 동일 함수를 이용해 글별 숫자·합계·중앙값을 다시 대조해요. DB·API·실제 모델을 실행하지 않아요. 이 스크립트는 원래 API 리허설을 대체하지 않고, 보관 자료의 숫자가 맞는지만 확인해요. [재계산 스크립트](./recalculate.py)

```sh
python3 recalculate.py
```
