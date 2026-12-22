응답과 반 이동 18조합에서 공개 명단과 보호자 수가 모두 예상과 맞았어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["두 보호자의 응답"] --> N1["참석 여부 확인"]
  N1["참석 여부 확인"] --> N2["현재 반 자녀 확인"]
  N2["현재 반 자녀 확인"] --> N3["보호자별 이름과 인원"]
```

| 둘째 가정의 아이 | 보호자 0명 | 1명 | 2명 | 합계 |
| --- | ---: | ---: | ---: | ---: |
| 현재 반에 있어요 | 4 | 4 | 1 | 9 |
| 다른 반으로 옮겼어요 | 6 | 3 | 0 | 9 |

**근거**  A `ad2958df` · A `apps/api/app/core/meetups.py:38–45` · `Docs/Step2/선택기능_화면_연결_안내.md:228–231` · A `Docs/Step1/기획서.md:174` · `Docs/Feedback/taewoong/멘토링-1128-반모임버스.md:2` · [원본 결과](results.json)

2026-12-17 대조한 18개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

[시험 코드](measure.py)에서 두 보호자의 참석·불참·무응답을 교차하고 둘째 가정의 반 이동 전후를 비교했어요. 첫 가정은 같은 반 자녀 둘과 다른 반 자녀 하나예요. 참석하면 같은 반 자녀 두 이름을 묶고 보호자 한 명으로 세요. 불참·무응답 명단과 수를 위한 별도 필드도 없었어요. 모임의 주최자 번호는 그대로예요. 응답 구성 함수만 확인했어요. [결과](results.json) · A `apps/api/app/core/meetups.py:38–47`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 가상 입력을 사용해요. [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/개인정보·동의-9/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
