짧게 조회하면 단계 표시 지연은 줄고 계산한 조회 문장 수는 늘었어요. 실제 동시 접속 부하는 재지 않았어요. [원본](results.json)

```mermaid
flowchart LR
  A[같은 업무 조건] --> B[저장 또는 진행 처리]
  B --> C[상태와 출처 대조]
  C --> D[확인한 결과와 남은 범위]
```

| 확인한 항목 | 결과 |
| --- | --- |
| 간격 0.25초 · 20연결 | 평균 표시 지연 0.124초 · 최대 0.240초 · 예상 DB 문장 679개 |
| 간격 1.0초 · 20연결 | 평균 표시 지연 0.480초 · 최대 0.890초 · 예상 DB 문장 277개 |

**근거** · A `apps/api/app/modules/requests/streams.py:17-18,26-80` · A `apps/api/app/core/scope.py:66-94` · [측정 스크립트](measure.py) · [원본](results.json)이에요. 기준 판은 `ad2958df`, 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·한계</summary>

20연결에 단계 네 개의 도착 시각과 완료 시각을 정했어요. 실제 진행 스트림 반복문에 가상 시계와 DB 반환을 넣어 각 연결을 순서대로 실행했어요. 이벤트 조회를 센 뒤 아이가 있는 보호자 범위 검사 두 문장과 시작 때 두 문장을 더해 예상 DB 문장 수를 계산했어요. [조건](measure.py)

가상 시계·반환 분포의 결과예요. 연결을 실제로 동시에 열거나 DB 처리시간·네트워크 지연·단절을 재지 않았어요. 679·277은 실제 SQL 계측값이 아니라 범위 검사 두 문장과 이벤트 한 문장을 적용한 계산값이에요. 표시 필드가 단계·시각뿐인지도 대조했어요. [원본](results.json)

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 모델 호출은 0회예요. [스크립트](measure.py)

```bash
while [ -f "$TEST_PRIORITY_FILE" ]; do sleep 5; done
P1N4_OUT="$EVIDENCE_DIR" bash "$SHARED_TESTDB" "$MEASURE_WT" "$EVIDENCE_DIR/measure.py::test_progress_poll" -q -s
```

다음 확인: 못 함 · 실제 동시 접속과 DB 처리시간은 재지 않았어요 · 태웅이 같은 동시 접속 수에서 두 간격의 지연·실제 SQL 수·자원 사용을 비교해요 [측정 범위](results.json)

</details>
