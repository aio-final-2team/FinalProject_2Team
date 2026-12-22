승인 30건 중 저장 단계에서 중단한 25건은 여섯 표가 모두 원래 값으로 돌아갔고, 정상 5건은 승인과 회신을 한 번씩 저장했어요. [원본](results.json)

```mermaid
flowchart TD
  A["카드 승인"] --> B["승인·요청·회신·이력 저장"]
  B --> C{"중간 실패"}
  C -->|있음| D["함께 취소"]
  C -->|없음| E["함께 저장"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 조건 | 중단 위치 5곳 × 5건 + 정상 5건 | [원본](results.json) |
| 중단 뒤 여섯 표 전체 일치 | 25/25건 | [원본](results.json) |
| 정상 승인·회신·전송 이력 | 각 5건 | [원본](results.json) |
| 정상 뒤 같은 판 재승인 | 5건 모두 409 | [원본](results.json) |

**근거** A `apps/api/app/modules/cards/cards.py:65-101,281-282,336-353` · `apps/api/app/core/db.py:29-34` · [건별 저장 결과](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

제품의 승인 함수와 DB 트랜잭션을 썼어요. 가상 요청과 카드를 SQL로 준비하고 승인 저장 뒤·승인 상태 저장 뒤·회신 추가 뒤·전송 상태 저장 뒤·카드 완료 저장 뒤에 예외를 넣었어요. 요청·카드·승인·회신·이력·알림의 전체 행을 전후 대조했어요. 정상 5건은 같은 판을 한 번 더 승인해 거절을 확인했어요. 프로세스 강제 종료·DB 서버 장애·서로 다른 연결의 동시 승인은 재지 않았어요. [실행 코드](measure.py) · [원본](results.json)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
cp data/evaluation/결정_근거/2026-12-17/서버·배포-18/measure.py tests/integration/db/test_p2n3_11190.py
EVIDENCE_OUT="$PWD/data/evaluation/결정_근거/2026-12-17" bash "$SHARED_TESTDB_WRAPPER" "$PWD" tests/integration/db/test_p2n3_11190.py::test_approval_atomicity_30 -q
```

</details>
