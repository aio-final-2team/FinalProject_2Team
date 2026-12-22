수정 전 두 반을 맡은 교사가 다른 반 전용 문서를 알림장 출처로 저장한 10건이 모두 DB에 남았어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["별빛반과 햇님반을 맡은 교사"] --> B["별빛반 아이 알림장 수정"]
  B --> C["별빛반 보호자용 문서"]
  B --> D["햇님반 교직원 전용 문서"]
  B --> E["햇님반 보호자용 또는 전체 공개 문서"]
  C --> F["10건 저장"]
  D --> G["10건 거절"]
  E --> H["다른 반 출처 10건 저장"]
```

| 문서 대상 | 공개 범위 | 시도 | 저장 | 거절 | 알림장 판 번호 |
| --- | --- | ---: | ---: | ---: | --- |
| 같은 반 | 보호자 | 10 | 10 | 0 | 1 → 2 |
| 다른 반 | 교직원 | 10 | 0 | 10 | 2 → 2 |
| 다른 반 | 보호자 | 5 | 5 | 0 | 2 → 3 |
| 다른 반 | 전체 | 5 | 5 | 0 | 2 → 3 |

**근거**  교사의 문서 열람 범위는 A `apps/api/app/modules/documents/ingest.py:60–67`, 출처 확인과 저장은 A `apps/api/app/modules/daily_notes/notes.py:387–437`에서 확인했어요. [실행별 원본](results.json)

<details>
<summary>무엇을 어떻게 확인했나요?</summary>

가상 원에서 별빛반 교사 한 명을 햇님반에도 배정하고 두 반 모두 담당 범위인지 확인했어요. 별빛반 아이 10명에게 알림장을 한 건씩 만든 뒤 같은 반 문서, 다른 반 교직원 전용 문서, 다른 반 보호자용 또는 전체 공개 문서 순서로 출처를 저장했어요. 다른 반 문서 3개는 모두 햇님반에만 연결했어요. [가상 원과 문서 설정](measure.py)

저장 요청 전후에 별도 연결로 알림장 본문과 판 번호를 읽었어요. 새 문서 번호와 판 증가를 함께 확인했고, 교직원 전용 문서는 422로 거절되고 이전 본문과 판이 유지됐어요. 발송과 보호자의 열람은 시험 범위에서 제외했어요. [건별 대조](results.json)

[발견] 문서의 공개 범위와 교사가 맡은 반은 검사하지만 아이의 반과 문서 대상 반을 대조하는 단계가 빠졌어요. 태웅이 수정한 뒤에는 같은 반 저장 10건과 교직원 전용 거절 10건을 유지하고 다른 반 전용 출처 저장이 0건인지 비교해요. A `apps/api/app/modules/daily_notes/notes.py:396–405`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 실행해요. 공용 시험 서버 래퍼 `testdb.sh` 경로를 `TESTDB_WRAPPER`에 지정해요. 래퍼 전용 빈 DB에서만 실행해요. [DB 확인](measure.py)

```bash
set -eo pipefail
export PYTHONDONTWRITEBYTECODE=1
export EVIDENCE_PATH="$PWD/data/evaluation/결정_근거/2026-12-17/알림장-10"
export PY="$(command -v python)"
"$PY" - <<'PY'
import os, shutil, subprocess, tempfile
from pathlib import Path
src=Path(os.environ["EVIDENCE_PATH"])
with tempfile.TemporaryDirectory(prefix="baseline_", dir="tests") as temp:
    script=Path(temp)/"test_baseline.py"
    shutil.copyfile(src/"measure.py",script)
    os.environ.update(MEDIA_DIR=str(Path(temp).resolve()/"media"),NOTE_BASELINE_OUT=str(src/"results.json"))
    subprocess.run(["bash",os.environ["TESTDB_WRAPPER"],os.getcwd(),str(script),"-q","-s","-p","no:cacheprovider"],check=True)
PY
```

</details>
