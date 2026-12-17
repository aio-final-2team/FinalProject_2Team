가상 상담·투약·귀가 45건에서 활성 원장이 있던 30건은 한 명에게만 알림을 저장했고, 활성 원장이 없던 15건은 수신자가 없었어요. [원본](results.json)

```mermaid
flowchart TD
  A["담당 없는 요청"] --> B{"같은 원의 활성 원장"}
  B -->|있음| C["번호순 한 명 선택"]
  B -->|없음| D["알림 저장 없음"]
  C --> E["같은 이력 중복 저장 방지"]
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 가상 조건 | 활성 원장 0·1·2명 × 요청 3종 × 5건 | [원본](results.json) |
| 활성 원장 있는 30건 | 각각 번호순 한 명에게만 저장 | [원본](results.json) |
| 활성 원장 없는 15건 | 알림 0건 | [원본](results.json) |
| 같은 이력을 두 번 전달 | 중복 알림 0건 | [원본](results.json) |
| 사람의 첫 확인 시간 | 재지 않았어요. | [원본](results.json) |

**근거** A `apps/api/app/modules/notifications/notifications.py:13-30,48-78` · [건별 수신자](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

실제 DB와 제품의 이력·알림 저장 함수를 썼어요. 가상 상담 카드와 담당 없는 투약·귀가 요청을 넣고, 번호가 더 빠른 비활성 원장과 다른 원의 활성 원장도 함께 두었어요. 같은 이력을 두 번 넣어도 알림은 하나였어요. 전달 작업·화면·사람 확인은 실행하지 않았어요. 활성 원장이 0명인 조건은 알림이 없으므로 운영에서는 수신자를 따로 확인해야 해요. [실행 코드](measure.py) · [원본](results.json)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
cp data/evaluation/결정_근거/2026-12-17/서버·배포-27/measure.py tests/integration/db/test_p2n3_11190.py
EVIDENCE_OUT="$PWD/data/evaluation/결정_근거/2026-12-17" bash "$SHARED_TESTDB_WRAPPER" "$PWD" tests/integration/db/test_p2n3_11190.py::test_fallback_recipients -q
```

</details>
