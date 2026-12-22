분류값이 빠지거나 틀리면 부탁으로 남지만, 형식이 맞는 잘못된 알림 분류까지 코드를 통해 바로잡지는 않아요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["문의 분류값 확인"] --> N1
  N1["빠짐과 잘못된 값은 부탁"] --> N2
  N2["허용값은 그대로 사용"]
```

| 가상 문의 | 표본 | 부탁 기본값의 처리 누락 | 부탁 기본값의 불필요 처리 후보 | 알림 기본값의 처리 누락 |
| --- | --- | --- | --- | --- |
| 알림 | 20 | 0 | 20 | 0 |
| 부탁 | 20 | 0 | 0 | 20 |
| 알림과 부탁 혼합 | 20 | 0 | 0 | 20 |

**근거**  A `apps/api/app/modules/requests/supervisor.py:20-31,44-75` · `Docs/Feedback/youngmin/intent_분류.md:5-10` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

종류별 가상 문장 20개에 값 없음·없는 문자열·목록·빈 값을 돌아가며 넣었어요. 현재 검증 함수는 60건 모두 부탁으로 남겼어요. 비교하는 알림 기본값은 가상 대안으로 계산했어요. 표의 불필요 처리는 실제 생성 카드가 아니라 알림 문장이 부탁으로 분류된 건수예요. [원본](results.json) · [측정 코드](measure.py)

혼합 문장에 형식이 맞는 `notice`를 주면 그대로 `notice`였어요. 문의 외 4종은 같은 값을 줘도 모두 `ask`였어요. 모델은 호출하지 않았고 실제 혼합 문장의 오분류율과 카드 수는 못 쟀어요. 태웅이 실제 분류 결과와 처리 카드를 연결해 확인해요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/문의·민원-17/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
