비슷한 이름의 원이 21곳 이상이면 20곳 조회에서 뒤쪽 원이 빠졌고, 가상 지역을 좁히면 대상 목록이 줄었어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["원 이름으로 찾아요"]
  N0 --> N1["이름·번호로 정렬해요"]
  N1 --> N2["상한 뒤의 원은 빠져요"]
```

| 이름이 비슷한 원 | 내부 함수 상한 | 표시 수 | 빠진 수 | 마지막 원 포함 | 지역4 결과 |
| --- | --- | --- | --- | --- | --- |
| 19 | 20 | 19 | 0 | 예 | 3 |
| 19 | 50 | 19 | 0 | 예 | 3 |
| 20 | 20 | 20 | 0 | 예 | 4 |
| 20 | 50 | 20 | 0 | 예 | 4 |
| 21 | 20 | 20 | 1 | 아니요 | 4 |
| 21 | 50 | 21 | 0 | 예 | 4 |
| 50 | 20 | 20 | 30 | 아니요 | 10 |
| 50 | 50 | 50 | 0 | 예 | 10 |

**근거**  A `apps/api/app/api/routes/onboarding.py:24-27`은 기본과 최대가 20곳이에요. A `apps/api/app/modules/accounts/onboarding.py:15-22`의 실제 조회 함수를 공용 시험 DB에서 실행했어요. [선택한 원 번호·이름](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

19·20·21·50곳을 만들고 이름 뒤 번호와 다섯 지역을 직접 배치했어요. 마지막 번호의 원을 찾는 조건이에요. 50곳은 내부 함수의 비교값이며 공개 API가 허용하는 값은 아니에요. 실제 원 이름 분포와 검색 성공률은 재지 않았어요. 태웅이 실제 명단에서 상한 도달·지역 재검색을 비교해야 해요. [조건과 결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. 가상 원을 준비하는 `seeded_db` 픽스처와 공용 시험 DB 래퍼에서 [측정 코드](measure.py)의 `test_directory_20_50`만 실행해요. 개인·운영 DB에는 연결하지 않아요. [입력과 실행 함수](measure.py)

공용 시험 래퍼 경로를 `TEST_DB_WRAPPER`로 지정한 환경에서 실행해요. [실행 함수](measure.py)

```bash
set -o pipefail
cp data/evaluation/결정_근거/2026-12-17/화면-6/measure.py tests/integration/db/test_screen_6_evidence.py
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 LANGSMITH_TRACING=false \
  bash "${TEST_DB_WRAPPER:?}" "$PWD" \
  tests/integration/db/test_screen_6_evidence.py -k test_directory_20_50 -q -s
```

</details>
