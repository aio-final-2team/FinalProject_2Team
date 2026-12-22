교사·보호자 각각 연결 20건과 해제 20건이 바로 다음 조회에 반영됐고 거부 이력 40건이 남았어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["배정이나 관계 변경 저장"] --> N1["아이 범위 조회"]
  N1["아이 범위 조회"] --> N2["허용 또는 거부"]
  N2["허용 또는 거부"] --> N3["거부 이력 재조회"]
```

| 역할 | 연결 뒤 허용 | 해제 뒤 404 | 남은 거부 이력 | 허용·거부 처리 시간 중앙값(µs) |
| --- | ---: | ---: | ---: | ---: |
| 교사 | 20/20 | 20/20 | 20 | 12281.5 · 27971 |
| 보호자 | 20/20 | 20/20 | 20 | 21031 · 36394 |

**근거**  A `ad2958df` · A `Docs/Step3/백엔드_구현_기록.md:56-58` · `apps/api/app/core/auth.py:29-39,59-63` · `apps/api/app/core/scope.py:19-72` · [원본 결과](results.json)

2026-12-17 대조한 80개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

[시험 코드](measure.py)는 공용 PostgreSQL 16의 실행별 시험 DB에 필요한 열만 만들고 아이 한 명의 당일 교사 배정과 보호자 관계를 각각 20번 연결·해제해요. 저장 직후부터 첫 범위 조회 트랜잭션 종료까지 재고 거부 시 별도 연결에 남은 이력도 다시 세요. 결과의 200은 함수가 아이 행을 반환했다는 표시예요. 404는 함수가 돌려준 오류 번호예요. 로그인·화면·복제 지연과 카드 재배정은 제외했어요. [결과](results.json) · A `apps/api/app/core/scope.py:19–72,75–109`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 공용 시험 DB 래퍼가 실행별 DB를 만들고 종료 때 지워요. 운영 환경이 제공하는 `YUCHION_TESTDB_WRAPPER`와 `YUCHION_TEST_PRIORITY_FILE` 경로를 사용해요. 우선 시험 표가 있으면 없어질 때까지 기다려요. [실행 파일](run.sh) [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bash data/evaluation/결정_근거/2026-12-17/개인정보·동의-10/run.sh 2>&1 | sed 's/^/[TEST] /'
```

</details>
