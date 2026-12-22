가상 시드에서 역할 3개와 조회 10개를 대조하자 HTTP 상태는 30/30, 최상위 필드는 30/30이 같았어요. [원본](results.json)

```mermaid
flowchart TD
  A["같은 역할과 조회"] --> B["모의 저장소"]
  A --> C["업무 DB"]
  B --> D["상태와 최상위 필드 비교"]
  C --> D
```

| 확인한 것 | 조건·결과 | 근거 |
| --- | --- | --- |
| 같은 가상 입력 | 역할 3개 × 조회 10개 | [원본](results.json) |
| HTTP 상태 일치 | 30/30 | [원본](results.json) |
| 최상위 필드 일치 | 30/30 | [원본](results.json) |
| 상태·필드·오류 분류 함께 일치 | 30/30 | [원본](results.json) |

**근거** A `apps/api/app/backend.py:7-79` · `apps/api/app/core/db.py:21-34` · `apps/api/app/core/config.py:75-77` · [조건별 반환](results.json)

<details>
<summary>조건·한계와 재현 방법</summary>

기준 판은 `ad2958dfe0059d6ebeb67435fb1b72a22d733840`이고 확인 날짜는 2026-12-17예요. [원본](results.json)

두 프로세스가 같은 가상 계정으로 실제 HTTP 라우터·인증·선택된 저장소를 읽었어요. 시작 시 점검은 실행하지 않았어요. 조회는 내 정보·요청·알림·카드·원 현황·동의·문서·알림장·기억·교사 목록이에요. 403·422 등 거절도 포함해요. HTTP 상태와 JSON 최상위 필드 이름·오류 분류만 비교했어요. 글 본문·목록 순서·중첩 필드·쓰기 결과가 같은지는 이 결과로 알 수 없어요. [실행 코드](probe.py) · [원본](results.json)

저장소 루트에서 아래 명령을 실행해요. DB를 쓰는 경우 SHARED_TESTDB_WRAPPER는 공용 시험 래퍼를 가리켜야 해요. 시험은 다른 우선 시험이 없을 때 하나씩 실행해요. 원본의 출처 응답 지문은 확인 시점별로 달라질 수 있어요.

```bash
cp data/evaluation/결정_근거/2026-12-17/서버·배포-17/measure.py tests/integration/db/test_p2n3_11190.py
EVIDENCE_OUT="$PWD/data/evaluation/결정_근거/2026-12-17" bash "$SHARED_TESTDB_WRAPPER" "$PWD" tests/integration/db/test_p2n3_11190.py::test_backend_contract_30 -q
```

</details>
