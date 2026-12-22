현행 거리 6에서 가상 연사 50쌍 중 35쌍이 갈라졌어요. 거리 8에서는 26쌍이 갈라졌고 다른 장면 50쌍의 오결합은 두 기준 모두 0쌍이었어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["같은 장면에서 시야를 옮긴 두 장"] --> D["두 사진의 밝기 변화 비교"]
  B["서로 다른 장면 두 장"] --> D
  C["원본과 흐린 사진"] --> D
  D --> E["다른 비트 수가 기준 이하"]
  E --> F["같은 묶음"]
  D --> G["기준 초과"]
  G --> H["따로 표시"]
```

| 거리 상한 | 연사 누락 / 50쌍 | 이동 1·2·3·4·5%별 누락 / 각 10쌍 | 다른 장면 오결합 / 50쌍 | 흐림 누락 / 50쌍 |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 39 | 1 · 8 · 10 · 10 · 10 | 0 | 0 |
| 6 | 35 | 1 · 6 · 9 · 9 · 10 | 0 | 0 |
| 8 | 26 | 0 · 2 · 6 · 8 · 10 | 0 | 0 |

**근거**  A `apps/api/app/core/feed_ai.py:10–13`에서 같은 업로드의 사진을 묶어요. A `agents/photos/quality.py:8–9,23–35`에서 회색조 9×8칸을 가로로 비교해 64비트를 만들고 다른 비트를 세요. 표는 [원본 결과](results.json)에서 가져왔어요.

<details>
<summary>시험 조건과 해석 범위</summary>

가상 장면 50개에서 같은 너비의 두 화면을 뽑았어요. 한쪽을 원본 너비의 1·2·3·4·5%만큼 옆으로 옮겨 각각 10쌍씩 연속 촬영을 흉내 냈어요. 아이의 움직임과 표정 변화는 재현하지 않았어요. [가상 연사](measure.py#L19-L23) · [표본 구성](measure.py#L34-L43)

다른 장면은 같은 원본 50장에 겹치지 않는 장면 50장을 난수 시드 0으로 뽑아 하나씩 짝지었어요. 별도로 원본과 이미 준비된 흐림 사진 50쌍도 비교했어요. A `data/fixtures/virtual_photos/README.md:11–16` · [표본 선정](measure.py#L11-L17) · [짝짓기](measure.py#L34-L43)

각 쌍을 두 장씩 따로 넣고 거리별로 한 번씩 묶었어요. 다른 장면이 묶이면 오결합, 같은 장면이 갈라지면 누락이에요. 세 장 이상이 연쇄로 묶일 때의 오결합이나 같은 배경의 다른 동작은 별도 시험이 필요해요. [묶기와 집계](measure.py#L25-L52) · A `agents/photos/quality.py:28–35`

거리 8에서도 시야가 5% 옮겨진 10쌍은 모두 갈라졌어요. 거리만 늘리는 안과 위치 차이를 보정하는 안을 같은 배경의 다른 장면까지 넣어 비교해야 해요. [이동 폭별 결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 환경으로 실행해요. NumPy 2.5.5와 Pillow 12.3.0을 사용했어요. [시험 코드](measure.py#L7-L30)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/사진-14/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
