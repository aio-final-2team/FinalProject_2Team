얼굴 찾기를 기다리는 동안 원 잠금을 얻을 수 있었고, 현재 추론 잠금의 동시 실행 수는 1개였어요. [측정 원본](results.json)

```mermaid
flowchart LR
  N0["사진 상태 읽기"] --> N1
  N1["원 잠금 없이 얼굴 찾기"] --> N2
  N2["저장 전 다시 상태 확인"]
```

| 추론 허용 수 | 사진 수 | 관찰한 최대 동시 수 | 완료 초 |
| --- | --- | --- | --- |
| 1 | 20 | 1 | 0.286 |
| 2 | 20 | 2 | 0.1626 |

**근거**  A `agents/photos/faces.py:19-21,70-73` · A `apps/api/app/modules/photos/class_photos.py:67-96` · [측정 원본](results.json) · [측정 코드](measure.py)

<details>
<summary>조건과 해석 범위</summary>

모델 응답을 10ms 대역으로 고정하고 사진 20개를 4개 스레드에서 호출했어요. 현재 잠금 1개와 비교용 세마포어 2개를 썼어요. 별도로 실제 사진 실행 함수의 검출을 멈춘 동안 다른 DB 연결에서 같은 원 잠금을 1.424ms에 얻었어요. 그 상태에서 사진을 제거하자 검출 뒤 처리가 종료됐어요. [원본](results.json) · [측정 코드](measure.py)

원 잠금 확인은 두 경로가 공유하는 검출 이전 구간을 거쳤고, 저장 구간은 기존 분기로 검사했어요. A의 저장 전 동의 확인은 코드 위치만 확인했어요. 가짜 응답은 CPU 경합을 재현하지 않으므로 실제 추론 1·2개의 속도 우열이나 아이 지정 대기 시간으로 확대하지 않아요. 모델 파일이 없어 그 비교는 못 했고 태웅이 모델이 준비된 환경에서 재야 해요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

기준 커밋은 `ad2958df`예요. Python 3.12 시험 환경과 기존 공용 시험 PG 래퍼를 사용해요. 새 PG 서버를 만들지 않아요. 공용 래퍼 위치는 `YC_SHARED_TESTDB`에 지정하고 우선 시험 안내 파일이 있으면 기다려요. 아래 수집 파일은 읽기 전용 제품 파일과 별도로 시험 폴더에 만들어요. [측정 코드](measure.py)

```bash
python3 - <<'PYTHON'
from pathlib import Path
Path('tests/integration/db/test_ledger_measure.py').write_text(
    "import runpy\ntest_measure = runpy.run_path('data/evaluation/결정_근거/2026-12-17/사진-21/measure.py')['test_measure']\n"
)
PYTHON
bash "${YC_SHARED_TESTDB:?공용 시험 래퍼 경로가 필요해요}" "$PWD" tests/integration/db/test_ledger_measure.py -q --tb=short
```

결과는 측정 코드 옆 `results.json`에 저장돼요. 로그는 공용 래퍼의 `[TEST]` 표시를 유지해요. 이 줄에서 실행한 표본과 제한은 위 조건을 따라요. [측정 코드](measure.py)

</details>
