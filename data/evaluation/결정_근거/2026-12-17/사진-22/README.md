현재 조회는 오래된 순으로 100장을 고르며, 하루 지난 사진과 동의가 없는 사진은 재전달 후보에서 빠졌어요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["처리 중 사진"] --> N1
  N1["5분 초과와 하루 미만 검사"] --> N2
  N2["동의 확인 후 오래된 100장"]
```

| 확인 조건 | 결과 |
| --- | --- |
| 1~120분 사진 120장과 경계 3장 | 120분부터 21분까지 100장 |
| 방금·하루·하루 넘음 | 모두 제외 |
| A 동의 불허 대역 | 선정 0장 |
| 가상 대기 1분 | 선정 100장·첫 전달과 중복 30장 |
| 가상 대기 5분 | 선정 100장·첫 전달과 중복 30장 |
| 가상 대기 10분 | 선정 90장·첫 전달과 중복 0장 |

**근거**  A `apps/api/app/modules/photos/class_photos.py:117-136` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

시험 DB의 사진은 나이를 1~120분에 1초씩 더해 넣었고, 별도 경계는 0·1440·1441분에 1초씩 더했어요. 조회·정렬·상한은 실제 SQL이고 동의 분기는 허용하지 않는 대역으로 재확인했어요. 나이가 정확히 5분·24시간인 경계는 코드의 엄격 부등호로 확인했으며 실측 표본은 1초를 더한 값이에요. [원본](results.json) · [측정 코드](measure.py)

대기 1·5·10분 비교는 별도 가상 분포예요. 120장을 동시에 올리고 처음 30장은 8분에 완료, 나머지 90장은 재전달도 실패하도록 정했어요. 점검은 대기값에 1초를 더한 시점에 한 번, 후보는 정해 둔 순서로 최대 100장이에요. 하루 뒤 90장이 남는 값은 입력 가정에 따른 것이며 운영 회복률을 잰 결과가 아니에요. 작업 전달과 외부 호출은 0회예요. [원본](results.json)

실제 지연·실패 로그의 분포를 못 찾아 최선의 대기값은 정하지 못했어요. 태웅이 첫 작업과 재전달의 완료 시각을 연결해 회복률을 확인해요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/사진-22/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
