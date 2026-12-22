두 항목 지연 25쌍에서 공통 180초 한도는 27항목을 인계했고, 현재 항목별 180초·실행 295초 한도는 16항목을 인계했어요. [원본](results.json)

```mermaid
flowchart LR
  N0["답변 항목 시작"] --> N1
  N1["항목 시작 180초 뒤 계산"] --> N2
  N2["실행 시작 295초 뒤와 비교"] --> N3
  N3["먼저 오는 때까지 대기"] --> N4
  N4["완료 또는 사람 인계"]
```

| 한도 | 항목 수 | 전체 시간 초과 인계 | 둘째 항목 인계 |
| --- | --- | --- | --- |
| 실행 공통 180초 | 50 | 27 | 22 |
| 현재 항목별 180초·전체 295초 | 50 | 16 | 11 |

**근거** A `apps/api/app/modules/orchestration/entry.py:172-194`와 `apps/api/app/modules/requests/runner.py:21`을 호출했어요. [Python 3.12 공식 문서](https://docs.python.org/3.12/library/concurrent.futures.html#concurrent.futures.Future.result)는 결과 대기 한도 동작을 설명해요. 확인 날짜는 2026-12-17이에요. [조건과 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

각 항목의 지연을 40·100·160·180·200초로 정해 순서가 다른 조합까지 25쌍을 만들었어요. 실제 벽시계 대기 없이 시계와 반환 객체를 대역으로 두고 현재 대기 함수를 실행했어요. 비교안은 같은 함수의 만료식만 실행 공통 180초로 바꿨어요. 공식 문서는 180초·295초를 권장하지 않아요. 실제 모델 지연 분포와 인계 뒤 실행 중 작업의 종료, 저장 소요시간은 측정하지 않았어요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`의 Python 3.12 시험 환경에서 공용 시험 서버 래퍼와 기준 판 작업 폴더를 인자로 넘겨요. 동시에 다른 측정을 시작하지 않아요. [실행 스크립트](run.sh) · [측정 코드](measure.py)

```bash
set -o pipefail
bash data/evaluation/결정_근거/2026-12-17/구조-17/run.sh "${SHARED_TESTDB_WRAPPER:?}" "$PWD"
```

</details>
