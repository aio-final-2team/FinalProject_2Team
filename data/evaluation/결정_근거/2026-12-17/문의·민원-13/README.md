오늘을 포함해 14일 전까지 읽으면 15일이 들어가며, 하루 상한을 넘는 자료는 기간을 늘려도 빠져요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["아이와 보호자 확인"] --> N1
  N1["날짜 범위 확인"] --> N2
  N2["하루 관찰 3건과 돌봄 5건 반환"]
```

| 과거 범위 | 허용한 날짜 수 | 관찰 반환 / 입력 186건 | 돌봄 반환 / 입력 217건 |
| --- | --- | --- | --- |
| 7일 | 8 | 24 | 40 |
| 14일 | 15 | 45 | 75 |
| 30일 | 31 | 93 | 155 |

**근거**  A `apps/api/app/modules/daily_notes/ports.py:25-34,52-58` · A `apps/api/app/modules/requests/ports.py:85-95` · A `apps/api/app/modules/documents/tools.py:20` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

가상 아이 한 명에게 31일 동안 매일 관찰 6건과 귀가 7건을 넣었어요. 같은 조회 함수의 과거 범위 상수만 7·14·30으로 바꿔 하루씩 읽었어요. 현재 값 14에서는 관찰 45건과 돌봄 75건이 나왔어요. 오늘 다음 날은 이 A 조회에서 허용하지 않아요. 입력과 세 조건의 날짜별 반환은 [원본](results.json)에 있어요.

날짜와 하루 건수를 고르게 정한 가상 분포예요. 실제 문의의 날짜 비율과 답변에 필요한 기록의 위치는 못 찾았어요. 이 수치로 14일이 최선이라고 말할 수 없어요. 태웅이 운영 질문의 날짜와 상한 도달 기록을 모아 누락을 비교해요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/문의·민원-13/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
