최근 50개만 읽으면 오래된 중요 공지가 입력에서 빠졌고, 같은 글 번호 목록은 요약 호출을 재사용했어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["못 본 글을 시각순으로 골라요"]
  N0 --> N1["최근 글만 요약에 넣어요"]
  N1 --> N2["같은 번호는 요약을 재사용해요"]
```

| 미확인 글 | 읽는 상한 | 요약 입력 수 | 중요 공지 중 입력 제외 | 두 번 조회의 요약 호출 |
| --- | --- | --- | --- | --- |
| 51 | 20 | 20 | 2 | 1 |
| 51 | 50 | 50 | 1 | 1 |
| 51 | 51 | 51 | 0 | 1 |
| 100 | 20 | 20 | 2 | 1 |
| 100 | 50 | 50 | 1 | 1 |
| 100 | 100 | 100 | 0 | 1 |

**근거**  A `apps/api/app/modules/feed/missed.py:29-40`의 실제 글 조회와 캐시 저장을 실행했어요. A `apps/api/app/core/missed.py:14-33`은 세 줄 응답 검사와 실패 처리를 맡아요. [글 번호 원본과 실패 반환](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

가상 글 51·100개의 맨 앞·가운데·맨 끝에 중요 공지를 하나씩 표시했어요. 상한 20·50·전체에서 요약 입력에 들어간 번호를 셌어요. 세 줄 문장은 대역이어서 의미 요약의 누락률을 재지는 않았어요. 요약 실패 대역에서도 글 수는 50개, 요약은 빈 목록, 상태는 `summary_failed`였어요. 이 조건의 일정 충돌은 빈 목록이에요. [조건과 반환](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. 공용 시험 DB 래퍼에서 [측정 코드](measure.py)의 `test_missed_cap_and_cache`만 실행해요. 모델 호출은 정해 둔 세 줄 또는 오류로 대신해 외부 요청이 없어요. [대역과 실제 조회 분리](measure.py)

공용 시험 래퍼 경로를 `TEST_DB_WRAPPER`로 지정한 환경에서 실행해요. [실행 함수](measure.py)

```bash
set -o pipefail
cp data/evaluation/결정_근거/2026-12-17/화면-10/measure.py tests/integration/db/test_screen_10_evidence.py
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 LANGSMITH_TRACING=false \
  bash "${TEST_DB_WRAPPER:?}" "$PWD" \
  tests/integration/db/test_screen_10_evidence.py -k test_missed_cap_and_cache -q -s
```

</details>
