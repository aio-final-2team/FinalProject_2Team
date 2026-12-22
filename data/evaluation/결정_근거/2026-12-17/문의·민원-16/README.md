보호자 검색은 원 공통 문서와 허용된 반 문서를 합치며, 다자녀 보호자는 반을 지정하면 그 반으로 다시 좁혀져요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["보호자 아이의 반 확인"] --> N1
  N1["공개 문서의 대상 반 대조"] --> N2
  N2["반 지정 조건을 한 번 더 적용"]
```

| 보호자 | 조회 반 | 상태 | 검색된 가상 문서 |
| --- | --- | --- | --- |
| 한 반 | 지정 없음 | 200 | 두 반 공통·원 공통·별빛반 |
| 한 반 | 별빛반 | 200 | 두 반 공통·원 공통·별빛반 |
| 한 반 | 햇살반 | 404 | 없음 |
| 두 반 | 지정 없음 | 200 | 두 반 공통·원 공통·별빛반·햇살반 |
| 두 반 | 별빛반 | 200 | 두 반 공통·원 공통·별빛반 |
| 두 반 | 햇살반 | 200 | 두 반 공통·원 공통·햇살반 |

**근거**  A `apps/api/app/modules/documents/search.py:86-125` · `Docs/Feedback/taewoong/FB-003-2.md:1-4` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

공통·별빛반·햇살반·두 반·교직원 전용 문서 5개를 시험 DB에 넣고 한 반 보호자와 두 반 보호자의 조회 6조합을 대조했어요. 실제 활성 조각 조회 SQL을 썼고, 검색 순위와 임베딩 호출은 제외했어요. 한 반 보호자의 다른 반 지정은 404였고, 교직원 문서는 6조합 모두 빠졌어요. [원본](results.json) · [측정 코드](measure.py)

여러 반 연결로 바꾼 계약은 기록돼 있지만 그 수치 선택을 승인한 날짜 있는 사람 결정은 찾지 못했어요. 이번 근거는 결정 기록 대신 실제 조회 결과예요. `Docs/Feedback/taewoong/FB-003-2.md:1-4`

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/문의·민원-16/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
