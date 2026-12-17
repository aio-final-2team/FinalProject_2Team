가상 검토 200건을 모두 읽는 요청은 20건씩 10회, 100건씩 2회였고, 첫 쪽 크기는 각각 6,402·31,843바이트였어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["담임 검토함에서 반을 골라요"]
  N0 --> N1["첫 쪽을 받아요"]
  N1 --> N2["다음 쪽까지 모두 읽어요"]
```

| 한 쪽 크기 | 요청 수 | 첫 쪽 중앙값(ms) | 첫 쪽 본문(바이트) | 전체 시간 중앙값(ms) |
| --- | --- | --- | --- | --- |
| 10 | 20 | 153.075 | 3222 | 2673.185 |
| 20 | 10 | 108.617 | 6402 | 1153.848 |
| 100 | 2 | 115.537 | 31843 | 246.453 |

**근거**  A `apps/api/app/api/routes/agent_reviews.py:26-30`은 기본 20건·최대 100건이에요. A `apps/api/app/modules/orchestration/review_actions.py:158-181`은 권한과 상태를 확인한 뒤 쪽을 나눠요. 원본 9개 기록의 합계·중앙값이 요약과 같아요. [실행별 원본](results.json) · [재계산 확인](audit.json)

<details>
<summary>조건과 해석 범위</summary>

같은 반의 가상 보충 요청 200건을 10·20·100건씩 세 번 읽은 원본이에요. 매번 고유 번호 200개가 있었어요. 처음 한 번씩의 본문 크기는 첫 조건값이에요. 시험 클라이언트 시간이며 외부 통신과 화면 그리기는 제외했어요. 시간 차이를 운영 속도의 순서로 확대하지 않아요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. 공용 시험 DB 래퍼와 `seeded_db` 픽스처에서 [측정 코드](measure.py)의 `test_review_paging`을 실행해요. 5432 운영 DB나 별도 시험 컨테이너를 사용하지 않아요. 원본 숫자는 [재계산 확인](audit.json)에서 별도로 확인해요.

공용 시험 래퍼 경로를 `TEST_DB_WRAPPER`로 지정한 환경에서 실행해요. [실행 함수](measure.py)

```bash
set -o pipefail
cp data/evaluation/결정_근거/2026-12-17/화면-16/measure.py tests/integration/db/test_screen_16_evidence.py
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 LANGSMITH_TRACING=false \
  bash "${TEST_DB_WRAPPER:?}" "$PWD" \
  tests/integration/db/test_screen_16_evidence.py -k test_review_paging -q -s
```

</details>
