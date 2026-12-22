전달 성공 뒤 응답만 잃는 대역에서는 즉시 반복 전송이 중복 접수를 늘렸고, 현재 방식은 API 시작을 막지 않았어요. (`results.json`)

```mermaid
flowchart LR
  A[전달 장애와 응답 유실] --> B[단일과 반복 전송]
  B --> C[접수와 중복 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 현재 단일 전송 | 6조합 · 접수 4회 · 중복 접수 0회 | `results.json` |
| 최대 3회 전송 대조 | 6조합 · 접수 11회 · 중복 접수 6회 | `results.json` |

근거: A `apps/api/app/core/jobs.py:51-79` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

실제 시작 검사·작업 전달 함수에 접속 오류와 작업 전송 대역을 넣었어요. 전송 간격 1초·최대 3회 대조와 정상·장애·응답 유실을 조합했어요. (`measure.py`)

실제 중개 서버, 실제 2초 경과, 실제 작업 실행, 자동 복구 시각은 측정하지 않았어요. 접수 중복과 업무 실행 중복은 달라요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: 못 함 · 실제 중개 서버와 작업 완료의 복구 자료가 없어요 · 태웅이 장애·응답 유실 때 재전달과 작업 중복을 따로 확인해요 (`results.json`)

</details>
