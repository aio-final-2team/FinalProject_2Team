투약·귀가의 정정 우선·완료 우선·동시 처리 10건에서 이전 판 완료와 중복 알림은 모두 0건이었어요. 동시 6건 중 정정이 먼저 된 건 2건이었어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["같은 판 확인"] --> B["보호자 정정과 완료 순서 경쟁"]
  B["보호자 정정과 완료 순서 경쟁"] --> C["새 판 재확인 또는 완료 뒤 정정 거절"]
  C["새 판 재확인 또는 완료 뒤 정정 거절"] --> D["같은 단계 재전송 대조"]
```

| 종류 | 순서 | 정정 응답 | 처음 완료 응답 | 이전 판 완료 | 완료 알림 | 중복 알림 |
| --- | --- | --- | --- | --- | --- | --- |
| 투약 | 정정 우선 | 201 | 409 | 0 | 1 | 0 |
| 투약 | 완료 우선 | 409 | 200 | 0 | 1 | 0 |
| 투약 | 동시 | 201 | 409 | 0 | 1 | 0 |
| 투약 | 동시 | 409 | 200 | 0 | 1 | 0 |
| 투약 | 동시 | 201 | 409 | 0 | 1 | 0 |
| 귀가 | 정정 우선 | 201 | 409 | 0 | 1 | 0 |
| 귀가 | 완료 우선 | 409 | 200 | 0 | 1 | 0 |
| 귀가 | 동시 | 409 | 200 | 0 | 1 | 0 |
| 귀가 | 동시 | 409 | 200 | 0 | 1 | 0 |
| 귀가 | 동시 | 409 | 200 | 0 | 1 | 0 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/core/care.py:91-135` · A `apps/api/app/modules/requests/care.py:47-77,96-113` · [원본](result.json) · [입력과 집계 코드](test_s14.py) · 확인 날짜 2026-12-17예요.

거래 승인 지침은 승인 뒤 데이터가 달라지면 승인을 다시 확인하도록 설명해요. 제품의 투약·귀가 절차와 법적 요건을 판정하는 자료로 사용하지 않았어요. [거래 승인 지침](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

종류마다 정정 우선 1건·완료 우선 1건·두 스레드 동시 처리 3건을 실행했어요. 정정이 먼저면 옛 판 완료가 409이고 새 판 재확인 뒤 완료해요. 완료가 먼저면 이후 정정이 409예요. 같은 판 확인·완료를 각각 두 번 보내 이력과 알림 수가 늘지 않는지 대조했어요. 미등록 인계자 귀가 5건에는 원장 알림이 각각 1건 있었어요. 적은 동시 실행 표본으로 모든 스케줄의 안전성을 증명하지는 않아요. [입력과 집계 코드](test_s14.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/검수·안전-14"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
