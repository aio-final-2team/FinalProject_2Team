예보 날짜 경계와 10초 전달값은 확인됐지만, 200자 인용은 뒤에 둔 필수 조건을 놓쳤어요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["예보 날짜 검사"] --> N1
  N1["외부 조회 제한"] --> N2
  N2["조문 앞부분 인용"]
```

| 조건 | 확인한 결과 |
| --- | --- |
| 예보 -1·0·3·4일 | 거절·허용·허용·거절 |
| 인용 100자 | 필수 조건 포함 10/30건 |
| 인용 200자 | 필수 조건 포함 20/30건 |
| 인용 400자 | 필수 조건 포함 30/30건 |
| 외부 지연 대역 | 호출기에 10초 전달, 시간 초과 오류 반환 |

**근거**  A `apps/api/app/modules/documents/public_sources.py:20,26,70-83` · A `apps/api/app/modules/documents/tools.py:132-142` · `tools/public_apis/common.py:11,38-51` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

필수 조건을 90·190·390자 뒤에 둔 가상 조문을 위치별 10개씩 만들었어요. 법령 저장만 대역으로 바꾸고 실제 인용 함수를 100·200·400자로 실행했어요. 200자는 20/30건에서 조건을 포함했어요. 실제 법 조항의 의미와 누락 빈도는 재지 않았어요. 외부 호출은 0회이며, 시간 초과는 즉시 오류를 내는 호출기로 재현했으므로 실제 10초를 기다려 확인한 결과가 아니에요. [원본](results.json) · [측정 코드](measure.py)

[기상청 공식 설명](https://www.data.go.kr/data/15084084/openapi.do)은 단기예보를 글피까지 제공한다고 해요(확인 2026-12-17). 10초와 200자의 우수성을 뒷받침하는 자료는 찾지 못했어요. 영민이 필요한 조건을 포함하는 인용 구간을 비교해요. [확인한 자료](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/문의·민원-14/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
