편집 전후·확인본·입력 판 변경 조건에서 보호한 글은 덮이지 않았고, 발송본이 있으면 재생성을 막았어요. [원본](results.json)

```mermaid
flowchart LR
  A[같은 업무 조건] --> B[저장 또는 진행 처리]
  B --> C[상태와 출처 대조]
  C --> D[확인한 결과와 남은 범위]
```

| 확인한 항목 | 결과 |
| --- | --- |
| 작성 전에 편집 | 20건 · 기대 결과 불일치 0건 |
| 작성 중 편집 | 20건 · 기대 결과 불일치 0건 |
| 작성 중 확인 | 20건 · 기대 결과 불일치 0건 |
| 편집과 입력 판 변경 | 20건 · 기대 결과 불일치 0건 |
| 보호하지 않은 대조 | 20건 · 기대 결과 불일치 0건 |
| 발송본 재생성 | 20건 · 기대 결과 불일치 0건 |
| 편집 없이 입력 판만 변경 | 20건 · 이전 결과 저장 0건 |

**근거** · A `apps/api/app/modules/daily_notes/runner.py:294-356,434-449` · A `apps/api/app/modules/daily_notes/notes.py:294-330` · A `apps/api/app/modules/daily_notes/review.py:133-155` · [측정 스크립트](measure.py) · [원본](results.json)이에요. 기준 판은 `ad2958df`, 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·한계</summary>

A와 기존 처리 경로에 한 아이의 자료만 넣고 실제 저장·편집·확인·재생성 함수를 호출했어요. 각 경로에서 조건별 10건이며 작성 반환 직전에 편집·확인·입력 변경을 배치했어요. 입력 판 단독 대조는 새 결과를 돌려주기 직전 입력 행만 바꾸었어요. [조건](measure.py)

모델이 돌려줄 문장은 정한 대역이고 실제 경과 시간을 늘리지 않았어요. 발송 상태는 외부 전송 없이 시험 DB에 넣었어요. 실측은 저장 순서·반환 상태이며 모델 정확도나 운영 지연율은 아니에요. [원본](results.json)

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 모델 호출은 0회예요. [스크립트](measure.py)

```bash
while [ -f "$TEST_PRIORITY_FILE" ]; do sleep 5; done
P1N4_OUT="$EVIDENCE_DIR" bash "$SHARED_TESTDB" "$MEASURE_WT" "$EVIDENCE_DIR/measure.py::test_late_preservation" "$EVIDENCE_DIR/measure.py::test_token_guard" -q -s
```

입력 판 단독 대조 원본은 [20건 결과](알림장-15-token/results.json)에 있어요.

다음 확인: — [측정 범위](results.json)

</details>
