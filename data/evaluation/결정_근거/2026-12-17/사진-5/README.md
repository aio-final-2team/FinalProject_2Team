검출 기준 0.6에서 학습을 1천 회에서 2천 회로 늘리니 자동 태그가 놓친 아이는 112건에서 107건으로 줄고 오부착은 0건에서 1건으로 늘었어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["가상 사진 133장"] --> B["검출 점수 0.5 이상 수집"]
  B --> C["기준 0.5 또는 0.6 또는 0.7 적용"]
  D["아이 21명의 정면과 옆모습"] --> E["원별 분류기 학습"]
  E --> F["자동 태그"]
  C --> F
  F --> G["사진별 명단 대조"]
```

| 검출 기준 | 학습 횟수 | 검출 얼굴 | 자동 태그 | 놓침 / 274건 | 오부착 | 학습(ms) | 학습부터 집계까지(ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.5 | 1000 | 330 | 162 | 112 | 0 | 425.52 | 678.37 |
| 0.5 | 2000 | 330 | 168 | 107 | 1 | 687.85 | 821.89 |
| 0.6 | 1000 | 315 | 162 | 112 | 0 | 364.30 | 533.19 |
| 0.6 | 2000 | 315 | 168 | 107 | 1 | 567.04 | 667.06 |
| 0.7 | 1000 | 287 | 160 | 114 | 0 | 280.36 | 461.39 |
| 0.7 | 2000 | 287 | 166 | 109 | 1 | 722.96 | 894.75 |

**근거**  A `agents/photos/faces.py:17,60–75`에서 검출 점수를 거르고 `agents/photos/org_model.py:30–55`에서 분류기를 학습해요. 133장 공통 검출·특징 추출에 걸린 321.4735초는 표의 시간에서 뺐어요. [시간 측정](measure.py#L43-L50) 표는 [원본 결과](results.json)에서 가져왔어요.

<details>
<summary>시험 조건과 해석 범위</summary>

가상 아이 21명의 정면과 옆모습을 기준으로 삼았어요. 교사가 추가 확인한 사진은 0장이에요. 기존 평가와 같은 방식으로 독사진과 거기서 만든 흐린 사진을 빼고 133장을 골랐어요. 정답은 사진마다 등장한 아이를 한 번씩 세어 총 274건이에요. [사진 선정](measure.py#L11-L27) · A `agents/photos/eval_faces.py:10–28`

저장된 검출값에는 0.6 미만이 없어서 시험 사진만 다시 검출했어요. 0.5 이상을 한 번 추출한 뒤 점수로 나눠서 여섯 조합에 같은 입력을 줬어요. 등록 사진은 저장된 값을 유지했어요. A `agents/photos/make_face_embeddings.py:14–31` · [검출 조건](measure.py#L36-L50)

아이 21명 모두 후보로 두고 확률 0.4와 본인 코사인 0.5를 적용했어요. 자동 태그에 없는 정답을 놓침으로, 정답표에 없는 태그를 오부착으로 셌어요. 자동으로 붙지 않은 후보와 검출 자체가 안 된 아이 모두 놓침에 들어가요. A `agents/photos/decide.py:8–38` · [집계](measure.py#L63-L71)

조합별로 저장한 분류기를 비우고 학습 횟수만 실행 중 바꿨어요. 학습률 2.0과 L2 0.0001은 고정했어요. 같은 얼굴 모음을 다시 넣으면 분류기를 재사용하는지도 확인했어요. 순서를 섞어 세 번 실행하고 사진별 결과 일치를 검사했어요. 시간은 세 번의 중앙값이에요. [반복과 시간](measure.py#L52-L89) · A `agents/photos/org_model.py:30–56`

검출 기준 0.5와 0.6은 학습 횟수별로 놓침과 오부착 수가 같았어요. 기준 0.6에서 학습 2천 회 때 잘못 붙은 사진은 `blurry/blurry-044.jpg`예요. 학습 시간에는 실행 환경의 영향도 있어요. [조건별 기록](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 환경으로 실행해요. NumPy 2.5.5, Pillow 12.3.0, insightface 0.7.3, onnxruntime 1.32.0을 사용했어요. 로컬 CPU 한 스레드를 썼어요. `PHOTO_MODEL_DIR` 아래 `models/buffalo_l`에 검출·인식 가중치 두 파일을 준비해요. 파일별 SHA-256은 [결과의 weights](results.json)에 있어요. A `data/evaluation/photos/measure_photo_cost.py:72–89`의 설정을 사용해요.

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
: "${PHOTO_MODEL_DIR:?}"
export PHOTO_MODEL_DIR
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/사진-5/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
