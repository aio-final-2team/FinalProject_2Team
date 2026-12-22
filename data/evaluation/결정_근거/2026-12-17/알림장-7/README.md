대표 사진이 3장까지라 필요한 장면이 앞 3장 밖이면 빠져요. 6장 요청은 거절돼요. 가상 알림장 30건에서 앞 1장을 고르면 필요한 사진이 25건, 앞 3장을 고르면 15건 빠졌어요. 현행 서버는 6장 요청 30건을 모두 거절했어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["활동 6개에 사진 한 장씩"] --> B["대표 사진 선택"]
  B --> C["1장 또는 3장"]
  B --> D["6장"]
  C --> E["필요한 사진이 들어갔는지 확인"]
  D --> F["현재 한도에서 거절"]
  D --> G["비교할 때만 6장 허용"]
  G --> E
```

| 조건 | 요청 거절 | 필요한 사진 누락 | 검토할 사진 합계 | 장당 2초 가정 | 장당 5초 가정 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1장 | 0/30 | 25/30 | 30장 | 60초 | 150초 |
| 3장 | 0/30 | 15/30 | 90장 | 180초 | 450초 |
| 6장 요청 | 30/30 | 산정 불가 | 0장 | 산정 불가 | 산정 불가 |
| 6장 허용 가정 | 0/30 | 0/30 | 180장 | 360초 | 900초 |

두 번 모두 같은 결과예요. 표는 한 번에 30건을 검토하는 조건이에요. [반복별 결과](results.json)

**근거**  A `apps/api/app/core/note_activities.py:30–73,80–114` · A `apps/web/src/features/notes/NotesPage.tsx:168–169,212–220` [실행별 원본](results.json)

<details>
<summary>무엇을 어떻게 확인했나요?</summary>

화면은 첫 활동에만 대표 사진 1장을 담아요. 서버의 대표 사진 검사 함수는 확인한 활동에서 중복을 빼고 3장까지 받아요. 6장을 받는 조건은 메모리에서 해당 한도만 늘려 비교했어요. [비교 코드](measure.py) · A `apps/web/src/features/notes/NotesPage.tsx:217–220`

각 알림장에 같은 원·반·날짜의 가상 사진 번호 6개를 뒀어요. 필요한 사진을 순서별로 5건씩 정한 뒤 앞에서부터 골랐어요. 누락은 통과한 건에서 지정한 번호가 반환 목록에 없을 때만 셌어요. 교사가 사진을 직접 고르면 누락 수가 달라질 수 있어요. [입력과 반환 순서](results.json)

검토 시간은 반환한 장수에 장당 2초와 5초를 각각 곱한 가정이에요. 원본의 `ns`는 서버 함수 처리 시간이에요. A의 `Docs/`와 `data/evaluation/`에서 교사가 대표 사진을 검토한 시간 기록은 못 찾았어요. 성주가 같은 30건에서 교사의 선택과 검토 시간을 재면 가정과 비교할 수 있어요. [시간 계산](measure.py)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 실행해요. Linux에서 API 시험 의존성을 설치한 Python 3.12 환경을 사용해요. [측정 코드](measure.py)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock LANGSMITH_TRACING=false
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
unset OPENAI_API_KEY NOTE_DRAFT_CONCURRENCY
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 "$(command -v python)" data/evaluation/결정_근거/2026-12-17/알림장-7/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
