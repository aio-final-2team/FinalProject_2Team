한 번 재시도하면 단발 오류를 회복했지만, 저장 뒤 응답 유실 대역에는 도구별 상태 차이와 중복 효과가 남았어요. [원본](results.json)

```mermaid
flowchart LR
  A[같은 업무 조건] --> B[저장 또는 진행 처리]
  B --> C[상태와 출처 대조]
  C --> D[확인한 결과와 남은 범위]
```

| 확인한 항목 | 결과 |
| --- | --- |
| 재시도 0회 · 60조건 | 대상 도구 성공 응답 0건 · 차단 60건 · 가상 효과 중복 0건 · 시도 60회 |
| 재시도 1회 · 60조건 | 대상 도구 성공 응답 20건 · 차단 30건 · 가상 효과 중복 5건 · 시도 95회 |
| 재시도 2회 · 60조건 | 대상 도구 성공 응답 35건 · 차단 15건 · 가상 효과 중복 5건 · 시도 110회 |

**근거** · A `agents/graphs/day_close.py:270-337,388-399` · A `apps/api/app/modules/daily_notes/day_close_tools.py:24,235-238` · [측정 스크립트](measure.py) · [원본](results.json)이에요. 기준 판은 `ad2958df`, 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·한계</summary>

활동 제안·초안 시작·재생성의 단발 실패 1회, 연속 실패 2회, 재시도 불가 오류, 저장 뒤 응답 유실을 정했어요. 각 조합 5건이며 실제 진행 그래프의 도구별 재시도 상한만 0·1·2회로 바꾼 대조를 실행했어요. [조건](measure.py)

도구의 저장 효과와 장애 횟수는 대역이에요. 성공은 대상 도구의 성공 응답이므로 전체 마감 완료와 달라요. 응답 유실 뒤 초안 상태가 이미 달라지면 같은 도구를 다시 고르지 않을 수 있어 성공 응답과 저장 효과도 나눠 읽어요. 실제 저장의 멱등성은 측정하지 않았어요. [원본](results.json)

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 모델 호출은 0회예요. [스크립트](measure.py)

```bash
while [ -f "$TEST_PRIORITY_FILE" ]; do sleep 5; done
P1N4_OUT="$EVIDENCE_DIR" bash "$SHARED_TESTDB" "$MEASURE_WT" "$EVIDENCE_DIR/measure.py::test_tool_retry" -q -s
```

다음 확인: 못 함 · 실제 도구의 저장 뒤 응답 유실 원본이 없어요 · 영민이 도구별 저장 성공·응답 실패와 같은 호출 재전달 때 중복 방지를 따로 확인해요 [측정 범위](results.json)

</details>
