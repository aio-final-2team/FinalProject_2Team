가상 예약 12건에서 필요한 예약을 고르게 고르면 3·5·전체 조회의 포함은 3·5·12건이에요. (`results.json`)

```mermaid
flowchart LR
  A[필요한 예약 12개] --> B[최근 예약부터 조회]
  B --> C[필요한 예약 포함 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 최근 3개 조회 | 12개 중 3개 포함 | `results.json` |
| 현재 5개 조회 | 12개 중 5개 포함 | `results.json` |
| 전체 조회 | 12개 중 12개 포함 | `results.json` |

근거: A `apps/api/app/modules/consultations/ports.py:60-72` · A `apps/api/app/modules/requests/ports.py:53-73` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

동일 기관·반·아이·담임의 날짜가 다른 취소 예약 12건을 만들고 실제 이력 함수와 상한만 바꾼 함수의 ID 순서를 대조했어요. (`measure.py`)

필요한 예약을 고르게 정한 가상 분포예요. 취소 예약도 조회 대상이라는 조건이며 실제 교사 사용 자료나 조회 성능 비교가 아니에요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: 못 함 · 실제 필요한 예약의 과거 순위 분포가 없어요 · 태웅이 교사가 찾은 예약의 순위를 모아 5개 상한을 정해요 (`results.json`)

</details>
