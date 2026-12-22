방향 표시 8종을 적용한 표식 그림 80개에서 보정 뒤 상자는 모두 화면 방향과 같았어요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["저장된 사진 픽셀"] --> N1
  N1["방향 표시를 반영해 세우기"] --> N2
  N2["화면 좌표로 검출하기"]
```

| 표식 그림 10개 × 방향 8종 | 상자 일치 | 불일치 |
| --- | --- | --- |
| 현재 방향 보정 | 80 | 0 |
| 저장 픽셀 그대로 | 10 | 70 |

**근거**  A `agents/photos/faces.py:60-75` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

비대칭 빨간 표식의 위치를 달리한 그림 10개를 만들고 방향 표시 1~8을 각각 붙였어요. 실제 검출 진입점의 이미지 해독·방향 보정·색 순서 변환을 실행했어요. 얼굴 검출기는 빨간 사각형을 찾는 대역이고, 기대 상자는 독립된 배열 변환으로 계산했어요. 반환 수는 조건마다 1개였어요. 실제 얼굴 인원과 검출 정확도를 잰 값은 아니에요. [원본](results.json) · [측정 코드](measure.py)

얼굴 모델 파일이 없어 실제 얼굴 모델에서 방향별 인원·상자를 비교하지 못했어요. 태웅이 같은 가상 얼굴 사진으로 확인해요. [Pillow 공식 설명](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html#PIL.ImageOps.exif_transpose)은 방향 표시에 맞춰 이미지를 변환하는 동작을 설명해요(확인 2026-12-17). [확인한 자료](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/사진-20/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
