한 종류의 평가가 최근 20건을 채우면 다른 두 종류가 현황에서 빠졌어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["평가를 시각순으로 읽어요"]
  N0 --> N1["최근 20건을 골라요"]
  N1 --> N2["시험 종류별 최신과 비교해요"]
```

| 가상 실행 분포 | 전체 기록 | 최근 20건의 종류 수 | 종류별 최신의 종류 수 |
| --- | --- | --- | --- |
| balanced | 30 | 3 | 3 |
| burst | 30 | 1 | 3 |

**근거**  A `apps/api/app/modules/cards/card_views.py:323-331`의 실제 원장 현황 함수를 호출했어요. 평가 30건의 시각·종류와 반환 기록을 저장했어요. [전체 반환과 비교](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

고르게 섞은 조건은 세 종류를 번갈아 넣었어요. 몰린 조건은 앞 10건에 두 종류, 뒤 20건에 남은 한 종류를 넣었어요. 종류별 최신은 비교 SQL이고 제품 반환 형식을 바꾼 결과가 아니에요. 실제 평가 실행 빈도와 원장의 발견 시간은 못 쟀어요. [배치와 비교 SQL](measure.py)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. 공용 시험 DB 래퍼에서 [측정 코드](measure.py)의 `test_overview_suite_diversity`만 실행해요. 가상 평가 기록을 지우고 각 분포를 새로 넣어요. [실행 조건](measure.py)

공용 시험 래퍼 경로를 `TEST_DB_WRAPPER`로 지정한 환경에서 실행해요. [실행 함수](measure.py)

```bash
set -o pipefail
cp data/evaluation/결정_근거/2026-12-17/화면-7/measure.py tests/integration/db/test_screen_7_evidence.py
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 LANGSMITH_TRACING=false \
  bash "${TEST_DB_WRAPPER:?}" "$PWD" \
  tests/integration/db/test_screen_7_evidence.py -k test_overview_suite_diversity -q -s
```

</details>
