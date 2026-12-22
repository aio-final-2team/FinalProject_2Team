동시 예약 30쌍씩에서 현재 자원 잠금과 DB 제약만 쓰는 대조 모두 한 건만 확정했어요. (`results.json`)

```mermaid
flowchart LR
  A[담임과 상담실 경합] --> B[두 요청의 동시 예약]
  B --> C[확정과 충돌 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 현재 자원 잠금 | 30쌍 · 중복 0건 · 충돌 30건 · 두 요청 누적 2,990.403ms | `results.json` |
| 자원 잠금 생략 대조 | 30쌍 · 중복 0건 · 충돌 30건 · 두 요청 누적 2,058.100ms | `results.json` |

근거: A `apps/api/app/modules/consultations/bookings.py:9-56` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

실제 예약 저장 함수로 두 DB 거래를 동시에 시작했어요. 담임 충돌·상담실 충돌·양쪽 충돌을 각 10쌍씩 실행하고 확정 행과 오류 응답을 읽었어요. (`measure.py`)

각 카드 잠금만 두는 방식 대신 자원 잠금을 생략한 DB 제약 대조예요. 시작 시각은 가상이고 DB 잠금·배제 제약은 실제예요. 공유 서버의 단회 누적 시간이어서 성능 우열·교착 재현을 뜻하지 않아요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: — (`results.json`)

</details>
