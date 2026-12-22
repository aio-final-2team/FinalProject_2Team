재작성 실패 20건은 앞 문장과 확인 표시를 보존했고, 후보 혼합 20건은 정상 60개만 남겼어요. [원본](results.json)

```mermaid
flowchart LR
  N0["앞 초안과 활동 후보"] --> N1
  N1["재작성 실패 확인"] --> N2
  N2["앞 문장과 확인 표시 유지"] --> N3
  N3["후보별 형식 확인"] --> N4
  N4["정상 후보만 교사에게 표시"]
```

| 조건 | 입력 | 보존·제외 | 확인 표시 누락 |
| --- | --- | --- | --- |
| 재작성 실패 | 20건 | 문장 보존 20건 | 0 |
| 정상 후보 | 3개씩 20건 | 보존 60개 | 0 |
| 형식 오류 후보 | 2개씩 20건 | 제외 40개 | 0 |

**근거** A `agents/graphs/daily_note.py:209-219`의 이전 초안 반환과 `apps/api/app/core/note_activities.py:205-228`의 후보별 검사를 호출했어요. [조건과 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

재작성 위치는 첫째·둘째 재작성으로 나누고 형식 오류·전송 실패 대역을 섞었어요. 첫 초안은 정상으로 만든 뒤 재작성만 실패시켰어요. 활동 후보는 사진 근거만 있는 정상 3개와 제목·확인 여부 형식이 틀린 2개를 섞었어요. 교사가 실제로 재사용한 비율과 문장 품질은 측정하지 않았어요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`의 Python 3.12 시험 환경에서 공용 시험 서버 래퍼와 기준 판 작업 폴더를 인자로 넘겨요. 동시에 다른 측정을 시작하지 않아요. [실행 스크립트](run.sh) · [측정 코드](measure.py)

```bash
set -o pipefail
bash data/evaluation/결정_근거/2026-12-17/검수·안전-18/run.sh "${SHARED_TESTDB_WRAPPER:?}" "$PWD"
```

</details>
