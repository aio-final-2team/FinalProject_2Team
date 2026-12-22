같은 가상 사진 3장을 변환했을 때 720p 결과가 1080p보다 작고 변환도 빨랐어요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["같은 사진 3장"] --> N1
  N1["비율 유지와 여백 채우기"] --> N2
  N2["무음 성장 영상"]
```

| 출력 | 실행 초 | 바이트 | 영상 길이 초 | 초당 장수 | 음성 스트림 |
| --- | --- | --- | --- | --- | --- |
| 1280×720 | 6.102 | 445608 | 6.520000 | 25/1 | 0 |
| 1920×1080 | 11.678 | 824196 | 6.520000 | 25/1 | 0 |

**근거**  A `apps/api/app/core/growth_videos.py:105-122` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

기존 가상 사진 자료에서 이름순 첫 3장을 썼어요. 720p는 실제 `encode`를 실행하고, 1080p 비교는 실행 인자의 축소·패딩 크기만 바꿨어요. 사진당 2.5초·전환 0.5초·초당 25장·H.264·무음·180초 제한은 같았어요. 입력 해시와 출력 규격을 [원본](results.json)에 남겼어요. [측정 코드](measure.py)

규격별 1회 실행이므로 반복 성능이나 최악 대기, 30프레임과의 차이는 못 말해요. 180초 제한에 실제 도달하지 않았어요. [FFmpeg 공식 필터 설명](https://ffmpeg.org/ffmpeg-filters.html#scale-1)은 비율 유지 축소를 설명하지만 이 서비스의 출력 규격이 최선임을 정하지는 않아요(확인 2026-12-17). [확인한 자료](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/사진-19/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
