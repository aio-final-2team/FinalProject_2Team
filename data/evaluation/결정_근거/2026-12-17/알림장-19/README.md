같은 판에서 시작한 두 수정은 판 번호를 보내면 하나를 막지만, 생략하면 먼저 저장한 수정이 덮여요. [원본](results.json)

```mermaid
flowchart LR
  A[같은 업무 조건] --> B[저장 또는 진행 처리]
  B --> C[상태와 출처 대조]
  C --> D[확인한 결과와 남은 범위]
```

| 확인한 항목 | 결과 |
| --- | --- |
| 판 번호 있음 20쌍 | 성공 20건 · 충돌 20건 · 먼저 저장한 수정 덮어쓰기 0건 |
| 판 번호 생략 20쌍 | 성공 40건 · 충돌 0건 · 먼저 저장한 수정 덮어쓰기 20건 |

**근거** · A `apps/api/app/modules/daily_notes/notes.py:404-443` · A `apps/api/app/api/schemas/actions.py:186-190` · [측정 스크립트](measure.py) · [원본](results.json)이에요. 기준 판은 `ad2958df`, 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·한계</summary>

같은 가상 알림장 한 건에서 판 번호 1을 읽은 두 호출을 동시에 시작했어요. 판 번호 있음·없음 각 20쌍이며 실제 저장 함수의 응답과 DB 본문·최종 판을 대조했어요. [조건](measure.py)

실제 화면을 조작하거나 운영의 생략 비율을 측정하지 않았어요. 기존 요청을 받는 설계와 데이터 손실 가능성의 차이만 확인했어요. [원본](results.json)

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 모델 호출은 0회예요. [스크립트](measure.py)

```bash
while [ -f "$TEST_PRIORITY_FILE" ]; do sleep 5; done
P1N4_OUT="$EVIDENCE_DIR" bash "$SHARED_TESTDB" "$MEASURE_WT" "$EVIDENCE_DIR/measure.py::test_version_pairs" -q -s
```

다음 확인: 고칠 것 · 태웅이 모든 수정 화면의 판 번호 전송 여부를 확인하고 생략을 허용할 범위와 충돌 처리 기준을 정해요 [측정 범위](results.json)

</details>
