알림·만료 초안 각 240행에서 잠긴 10행을 건너뛰고, 해제 뒤 남은 행까지 처리했어요. (`results.json`)

```mermaid
flowchart LR
  A[잠금 10행과 대기열 240행] --> B[잠긴 행을 건너뛰며 처리]
  B --> C[해제 뒤 남은 행 처리]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 알림 · 50행씩 | 잠금 중 5번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 2,519.996ms | `results.json` |
| 알림 · 100행씩 | 잠금 중 3번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 2,445.835ms | `results.json` |
| 알림 · 200행씩 | 잠금 중 2번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 1,782.763ms | `results.json` |
| 만료 초안 · 50행씩 | 잠금 중 5번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 52.522ms | `results.json` |
| 만료 초안 · 100행씩 | 잠금 중 3번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 40.957ms | `results.json` |
| 만료 초안 · 200행씩 | 잠금 중 2번에 230행 · 해제 뒤 10행 · 잠금 중 관찰 누적 13.289ms | `results.json` |

근거: A `apps/api/app/modules/notifications/delivery.py:37-51` · A `apps/api/app/modules/consultations/notes.py:119-127` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

알림은 실제 발송 상태 저장 함수, 초안은 실제 만료 삭제 함수를 썼어요. SQL의 상한만 50·100·200으로 바꾼 대조를 두고 10행의 별도 거래 잠금을 유지했어요. (`measure.py`)

행 수·대기 시각이 정해진 가상 대기열이에요. 공유 서버의 단회 시간이며 실제 사용량·최적 단위·외부 발송 처리량을 뜻하지 않아요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: — (`results.json`)

</details>
