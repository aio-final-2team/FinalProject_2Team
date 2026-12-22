가상 단체 사진 50장을 세 번 다시 읽었어요. 원래 상자에서 겹침 기준 0.3·0.5·0.7 모두 매번 137개를 복구했고 오연결은 없었어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["미확정 얼굴의 상자"] --> B["사진에서 얼굴 다시 찾기"]
  B --> C["가장 많이 겹치는 얼굴 선택"]
  C --> D["기준 이상이면 특징값 반환"]
  C --> E["기준 미만이면 복구 중지"]
  D --> F["원래 얼굴과 같은지 대조"]
```

| 오른쪽 이동 폭 | 겹침 기준 | 복구 / 137개 | 복구 실패 | 오연결 |
| ---: | ---: | ---: | ---: | ---: |
| 0% | 0.3 | 137 | 0 | 0 |
| 0% | 0.5 | 137 | 0 | 0 |
| 0% | 0.7 | 137 | 0 | 0 |
| 10% | 0.3 | 137 | 0 | 0 |
| 10% | 0.5 | 137 | 0 | 0 |
| 10% | 0.7 | 137 | 0 | 0 |
| 25% | 0.3 | 137 | 0 | 0 |
| 25% | 0.5 | 137 | 0 | 0 |
| 25% | 0.7 | 0 | 137 | 0 |
| 40% | 0.3 | 137 | 0 | 0 |
| 40% | 0.5 | 0 | 137 | 0 |
| 40% | 0.7 | 0 | 137 | 0 |

**근거**  A `apps/api/app/core/class_photos.py:51–89`에서 미확정 얼굴 특징값을 비우고 두 상자의 교집합 넓이를 합집합 넓이로 나눠요. A `apps/api/app/modules/photos/class_photos.py:148–167`에서 삭제한 얼굴은 건너뛰어요. 세 번의 집계가 같아 한 번의 수를 표시했어요. [반복 검사](measure.py#L66-L76) 표는 [원본 결과](results.json)에서 가져왔어요.

<details>
<summary>시험 조건과 해석 범위</summary>

가상 단체 사진 두 종류에서 난수 시드 0으로 50장을 뽑았어요. 보관한 시험용 상자마다 미확정 상태를 만들고 특징값이 비워지는지, 삭제 표시를 구분하는지 확인했어요. 권한 검사와 DB 저장은 시험하지 않았어요. A `data/fixtures/virtual_photos/README.md:3–16` · [표본과 상태 확인](measure.py#L22-L52)

사진마다 다시 찾은 얼굴을 세 기준에 함께 넣고 이 과정을 세 번 반복했어요. 원래 시험 특징값과 내적이 0.99를 넘는 새 얼굴이 하나뿐인지 먼저 확인했어요. 이 얼굴과 다른 특징값을 돌려주면 오연결, 값이 없으면 복구 실패예요. 아이 이름은 채점하지 않았어요. [판정과 집계](measure.py#L35-L74)

0.5는 제품 함수를 그대로 실행했어요. 나머지는 함수의 비교값만 메모리에서 바꿨어요. 상자를 오른쪽으로 폭의 10·25·40% 옮긴 조건은 좌표 차이의 영향을 보기 위한 가정이에요. 실제 좌표가 이만큼 달라지는 빈도는 알 수 없어요. [비교 조건](measure.py#L26-L33) · [위치 변화](measure.py#L53-L64)

상자를 폭의 25% 옮겼을 때 0.5에서는 전부 복구했고 0.7에서는 전부 실패했어요. 40%에서는 0.3만 전부 복구했어요. 이 표본에서는 어느 기준에서도 오연결이 없어 0.5가 오연결을 더 잘 막는지는 판단할 수 없어요. [조건별 결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 환경으로 실행해요. API 시험 환경에 NumPy 2.5.5, Pillow 12.3.0, insightface 0.7.3, onnxruntime 1.32.0을 사용했어요. 로컬 CPU 한 스레드를 썼어요. `PHOTO_MODEL_DIR` 아래 `models/buffalo_l`에 검출·인식 가중치 두 파일을 준비해요. 파일별 SHA-256은 [결과의 weights](results.json)에 있어요. A `data/evaluation/photos/measure_photo_cost.py:72–89`의 설정을 사용해요.

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
: "${PHOTO_MODEL_DIR:?}"
export PHOTO_MODEL_DIR
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/사진-9/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
