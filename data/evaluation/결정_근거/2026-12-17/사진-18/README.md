62일은 양 끝 날짜를 포함한 상한이며, 93일 조회는 현재 검사에서 거절돼요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["급식 사진 날짜 입력"] --> N1
  N1["역순과 62일 초과 거절"] --> N2
  N2["원 단위 사진 목록 반환"]
```

| 조회 일수 | 현재 검사 | 가상 목록 건수 | JSON 바이트 | 조회 중앙값 ms |
| --- | --- | --- | --- | --- |
| 31 | 허용 | 31 | 3235 | 3.694 |
| 62 | 허용 | 62 | 6459 | 3.059 |
| 93 | 거절 | 93 | 9683 | 2.872 |

**근거**  A `apps/api/app/core/photos.py:5,17-19` · A `apps/api/app/modules/photos/photos.py:21-29` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

가상 급식 93일을 넣고 같은 원의 목록을 구간별 5번 읽었어요. 93일 비용 비교에서만 날짜 검사를 건너뛰었고 SQL과 직렬화는 같았어요. 날짜 역순도 거절됐어요. 크기는 공백 없는 UTF-8 JSON이고, 시간은 네트워크 전송을 제외한 함수 실행이에요. [원본](results.json) · [측정 코드](measure.py)

가상 목록은 날짜마다 한 장이에요. 93일이 더 빠르게 보이는 차이는 짧은 측정·캐시·다른 작업의 영향을 받으므로 성능 우열로 읽지 않아요. 운영 요청량과 두 달을 정한 날짜 있는 결정 기록은 못 찾았어요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/사진-18/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
