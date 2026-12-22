일곱 점검 함수의 반환을 대역으로 정한 조건에서 한 곳씩 실패시켜도 뒤 단계 누락은 0건이었어요. 바로 이어 호출한 점검은 49개 단계가 모두 성공했어요. [원본](results.json)

```mermaid
flowchart TD
  A["일곱 단계 점검"] --> B{"한 단계 실패"}
  B --> C["단계·오류 종류 기록"]
  C --> D["뒤 단계 계속"]
  D --> E["다음 호출에서 재확인"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 가상 실패 | 일곱 단계에 한 번씩, 점검 14회 | [원본](results.json) |
| 실패 호출의 뒤 단계 누락 | 0건 | [원본](results.json) |
| 바로 이어 호출한 점검 | 7회 × 7단계 = 49개 성공 | [원본](results.json) |
| 로그 본문 노출 | 일곱 조건 모두 없었어요. | [원본](results.json) |
| 실제 복구 시간 | 측정하지 않았어요. | [원본](results.json) |

**근거** A `apps/api/app/core/jobs.py:11-17` · `apps/api/app/worker.py:100-119` · [조건별 호출 기록](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

제품의 점검 순서와 예외 격리 함수는 그대로 실행했어요. DB·모델·발송 대신 단계별 반환과 실패를 대역으로 정했고, 전달 함수는 호출 목록만 남겼어요. 일곱 단계 각각을 한 번 실패시킨 다음 곧바로 같은 점검을 다시 호출했어요. 원본의 밀리초는 대역 코드 실행 비용이며 실제 장애 복구 시간이 아니에요. 300초의 다음 예약 시각까지 기다리거나 밀린 대기열을 처리하지 않았어요. [실행 코드](measure.py) · [원본](results.json)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
cp data/evaluation/결정_근거/2026-12-17/서버·배포-24/measure.py tests/integration/db/test_p2n3_11190.py
EVIDENCE_OUT="$PWD/data/evaluation/결정_근거/2026-12-17" bash "$SHARED_TESTDB_WRAPPER" "$PWD" tests/integration/db/test_p2n3_11190.py::test_isolated_steps -q
```

</details>
