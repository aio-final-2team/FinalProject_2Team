같은 반복 일정을 잘못 경고하지 않았지만, 한 회차만 옮긴 일정은 14일 기준에서도 15쌍을 놓쳤어요. (`results.json`)

```mermaid
flowchart LR
  A[두 자료의 반복 행사] --> B[서로 가까운 날짜 비교]
  B --> C[경고한 날짜 쌍 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 7일 기준 | 40상황 · 오탐 0쌍 · 누락 20쌍 | `results.json` |
| 14일 기준 | 40상황 · 오탐 0쌍 · 누락 15쌍 | `results.json` |
| 28일 기준 | 40상황 · 오탐 0쌍 · 누락 15쌍 | `results.json` |

근거: A `apps/api/app/core/calendar.py:41-81` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

두 자료의 6회 반복 일정, 주기 7·28일과 이동 0·1·8·15일의 조합을 시작일 5개로 만들었어요. 각 기준 40상황의 날짜 쌍을 정답과 대조했어요. (`measure.py`)

기간·이동량을 정한 가상 분포예요. 운영 오류율이나 14일이 최선이라는 결과는 아니에요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: 고칠 것 · 태웅이 반복 회차를 구분하는 기준과 겹친 날짜의 정정 표시를 정해 누락 15쌍을 다시 확인해요 (`results.json`)

</details>
