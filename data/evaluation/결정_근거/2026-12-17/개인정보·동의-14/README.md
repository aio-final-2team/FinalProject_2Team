입력값을 숨겨도 고유값 중복 오류 10건은 모두 DB 상세문에 가상 문구가 남았어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["가상 문구 저장"] --> N1["길이 초과 또는 중복"]
  N1["길이 초과 또는 중복"] --> N2["DB 상세문 확인"]
  N2["DB 상세문 확인"] --> N3["전체 예외문과 매개변수 비교"]
```

| 오류 | 매개변수 숨김 | 매개변수에 남음 | DB 상세문에 남음 | 전체 예외문에 남음 |
| --- | --- | ---: | ---: | ---: |
| 길이 초과 | 끔 | 10/10 | 0/10 | 10/10 |
| 길이 초과 | 켬 | 0/10 | 0/10 | 0/10 |
| 고유값 중복 | 끔 | 10/10 | 10/10 | 10/10 |
| 고유값 중복 | 켬 | 0/10 | 10/10 | 10/10 |

**근거**  A `ad2958df` · #517, A `Docs/Step5/개인정보_법령_대조.md:47`, `apps/api/app/core/db.py:24-25` · [SQLAlchemy 매개변수 숨김](https://docs.sqlalchemy.org/en/20/core/engines.html#hiding-parameters) (2026-12-17 확인) · [원본 결과](results.json)

[출처 확인 기록](sources-verification.json)은 공개 응답의 URL·확인 날짜·지문과 대조한 범위를 담아요. 확인 날짜는 2026-12-17이에요.

2026-12-17 대조한 40개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

공용 PostgreSQL 16의 실행별 시험 DB의 임시 표에서 같은 가상 문구로 길이 초과(22001)와 중복(23505)을 각각 재현했어요. A 엔진과 숨김을 끈 비교 엔진에서 예외문 전체, 드라이버 오류문, SQL 뒤 매개변수 부분을 따로 셌어요. 실제 로그 수집·보관 여부는 확인하지 않았어요. [시험 코드](measure.py) · [결과](results.json)

[SQLAlchemy 엔진 문서](https://docs.sqlalchemy.org/en/20/core/engines.html#hiding-parameters)에서 설명하는 대상은 SQL 매개변수예요(2026-12-17 확인). [발견] 중복 오류 상세문에서 같은 값이 보이므로 기록할 오류 항목을 따로 정해야 해요. [결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 공용 시험 DB 래퍼가 실행별 DB를 만들고 종료 때 지워요. 운영 환경이 제공하는 `YUCHION_TESTDB_WRAPPER`와 `YUCHION_TEST_PRIORITY_FILE` 경로를 사용해요. 우선 시험 표가 있으면 없어질 때까지 기다려요. [실행 파일](run.sh) [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bash data/evaluation/결정_근거/2026-12-17/개인정보·동의-14/run.sh 2>&1 | sed 's/^/[TEST] /'
```

</details>
