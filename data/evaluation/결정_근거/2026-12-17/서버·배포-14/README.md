카드 20장의 보류·재개·승인 이력 80개로 재구성한 상태가 저장 상태와 모두 맞았어요. (`results.json`)

```mermaid
flowchart LR
  A[회신 카드 20장] --> B[보류와 재개 후 승인]
  B --> C[이력과 현재 상태 대조]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 처리 이력 | 80개 | `results.json` |
| 교사 결정 | 60개 | `results.json` |
| 최종 상태 불일치 | 0장 | `results.json` |
| 상태 열과 잘못된 값 | 문자열 text · DB 오류 23514로 거부 | `results.json` |
| 과거 이력 직접 수정 | DB 역할에서는 허용 · 별도 거래에서 되돌림 | `results.json` |

근거: A `Docs/Step2/DB_스키마_설계서.md:1194-1197` · A `apps/api/app/modules/cards/cards.py:340-369` · A `apps/api/app/modules/requests/events.py:11-37` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

교사 계정으로 보류·재개·승인 결정을 저장했어요. 사건 번호 순서의 업무 동작으로 카드 상태를 재구성하고 최종 done·판 4·결정 3개를 대조했어요. (`measure.py`)

가상 카드 20장의 한 흐름만 확인했어요. 모든 상태 전이·장애 복구·이력 불변 권한을 보장하지 않아요. 과거 이력 수정 시험은 별도 거래에서 되돌렸어요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: — (`results.json`)

</details>
