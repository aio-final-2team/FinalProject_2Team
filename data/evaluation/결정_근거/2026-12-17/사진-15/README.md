장수나 전송 크기 한도를 넘는 요청은 저장 전에 거절돼요. 한도를 늘려 저장하면 메모리와 처리 시간이 함께 늘었어요. 장당 5 MiB인 반 사진을 20장에서 30장으로 늘리면 최고 상주 메모리 중앙값이 205.1 MiB에서 254.9 MiB로 늘었어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["가상 사진 묶음"] --> B["전체 전송 크기 확인"]
  B -->|초과| C["413 거절"]
  B -->|통과| D["파일 수와 사진 검사"]
  D -->|장수 초과| E["422 거절"]
  D -->|통과| F["모의 저장소에 저장"]
  F --> G["저장 장수와 용량 대조"]
```

| 경로 | 장수 | 장당 크기 | 응답 코드 | 저장 장수 | 처리 시간 중앙값 | 최고 상주 메모리 중앙값 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 반 사진 | 5 | 2 MiB | 201 | 5 | 0.4초 | 99.0 MiB |
| 반 사진 | 5 | 5 MiB | 201 | 5 | 0.6초 | 129.8 MiB |
| 반 사진 | 10 | 2 MiB | 201 | 10 | 0.6초 | 108.9 MiB |
| 반 사진 | 10 | 5 MiB | 201 | 10 | 1.1초 | 154.8 MiB |
| 반 사진 | 20 | 2 MiB | 201 | 20 | 1.1초 | 128.8 MiB |
| 반 사진 | 20 | 5 MiB | 201 | 20 | 2.1초 | 205.1 MiB |
| 반 사진 | 30 | 2 MiB | 422 | 0 | 0.3초 | 84.7 MiB |
| 반 사진 | 30 | 5 MiB | 413 | 0 | 0.1초 미만 | 90.0 MiB |
| 피드 | 5 | 2 MiB | 201 | 5 | 1.6초 | 106.5 MiB |
| 피드 | 5 | 5 MiB | 201 | 5 | 2.1초 | 134.6 MiB |
| 피드 | 10 | 2 MiB | 201 | 10 | 2.4초 | 116.5 MiB |
| 피드 | 10 | 5 MiB | 201 | 10 | 2.9초 | 159.4 MiB |
| 피드 | 20 | 2 MiB | 422 | 0 | 0.2초 | 84.7 MiB |
| 피드 | 20 | 5 MiB | 413 | 0 | 0.1초 미만 | 90.0 MiB |
| 피드 | 30 | 2 MiB | 413 | 0 | 0.1초 미만 | 81.0 MiB |
| 피드 | 30 | 5 MiB | 413 | 0 | 0.1초 미만 | 90.0 MiB |
| 반 한도 확대 | 30 | 2 MiB | 201 | 30 | 1.8초 | 149.2 MiB |
| 반 한도 확대 | 30 | 5 MiB | 201 | 30 | 3.9초 | 254.9 MiB |

각 조건을 5회 반복했고 같은 조건의 응답 코드와 저장 장수는 매번 같았어요. [90건 원본](results.json)

**근거**  A `apps/api/app/core/constants.py:102–110` · A `apps/api/app/api/routes/class_photos.py:24–67` · A `apps/api/app/api/routes/feed.py:34–88` [실행별 원본](results.json)

<details>
<summary>무엇을 어떻게 확인했나요?</summary>

가상 사진 `data/fixtures/virtual_photos/scenes/solo-001.jpg`의 JPEG 부가 영역에 빈 바이트를 채워 2 MiB와 5 MiB를 만들었어요. 같은 사진을 반복해 요청 크기만 바꿨어요. 저장 뒤에도 장당 크기를 대조했어요. 해상도와 촬영 장면의 차이는 포함하지 않았어요. [입력과 파일 검사](measure.py)

반 사진 요청은 최대 101 MiB, 피드는 51 MiB예요. 이 값을 넘으면 사진 장수를 세기 전에 거절해요. 30장 저장 비용은 반 사진의 한도만 30장·151 MiB로 늘린 별도 실행에서 쟀어요. 거절 시간과 저장 완료 시간을 구분해요. [조건별 원본](results.json) · A `apps/api/app/api/routes/class_photos.py:24,37–61`

한 요청씩 새 프로세스에서 실행해 반환 또는 거절까지 잰 시간과 해당 프로세스 전체의 최고 상주 메모리를 기록했어요. 네트워크, DB, 반 사진의 뒤이은 얼굴 분석은 제외했어요. 피드는 모의 저장 도중 사진 묶기와 고정 자료 기반 분석을 거쳐요. 성공 코드는 경로에 선언된 201로 기록했어요. [측정 코드](measure.py) · A `apps/api/app/mock/feed.py:193–227` · A `apps/api/app/api/routes/feed.py:96–99`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 실행해요. Linux에서 API 시험 의존성을 설치한 Python 3.12 환경을 사용해요. [측정 코드](measure.py)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock LANGSMITH_TRACING=false
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
unset OPENAI_API_KEY NOTE_DRAFT_CONCURRENCY
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 "$(command -v python)" data/evaluation/결정_근거/2026-12-17/사진-15/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
