가상 사진에서 분석 저장 전 철회, 공개 뒤 철회, 반 이동 각 10장 모두 보호자 목록·표지 후보·활동 제안에서 빠졌어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["반 사진"] --> B["분석 저장 전 동의 확인"]
  B --> C["공개 뒤 동의와 소속 반 재확인"]
  C --> D["보호자 목록과 표지"]
  C --> E["활동 제안 전 처리 상태와 AI 허용 확인"]
```

| 조건 | 장수 | 보호자 목록에 남음 | 표지 후보에 남음 | 활동 제안에 전달 |
| --- | --- | --- | --- | --- |
| 정상 공개 | 20 | 20 | 20 | 20 |
| 분석 저장 전 얼굴 동의 철회 | 10 | 0 | 0 | 0 |
| 공개 뒤 얼굴 동의 철회 | 10 | 0 | 0 | 0 |
| 공개 뒤 다른 반으로 이동 | 10 | 0 | 0 | 0 |

**근거**  A `apps/api/app/modules/photos/ports.py:44-88,168-183`에서 동의와 반을 대조해요. 보호자 목록은 A `apps/api/app/modules/photos/class_photos.py:228-237`, 활동 제안은 A `apps/api/app/modules/daily_notes/notes.py:34-57`에서 확인했어요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

가상 아이 한 명이 표시된 사진 30장에 A 배정을 남겼어요. 20장은 정상 공개 후 대조하고 이 중 10장은 반을 옮겨 다시 봤어요. 원래 반으로 되돌리고 얼굴 동의를 거둔 뒤 나머지 공개 사진 10장을 확인했어요. 처리 중이던 별도 10장은 분석 결과 저장 단계에서 모두 거절됐어요. [측정 코드](measure.py)

사진 파일과 얼굴 모델 없이 가상 얼굴 판정을 넣었어요. 표지는 처리 중 사진을 제외하는 A 조건으로 읽었어요. 활동 제안은 한 장씩 넣고 제안 함수에 도달했는지만 봤어요. 여러 아이가 함께 나온 사진이나 실제 발송 결과는 확인하지 않았어요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 시험 환경으로 실행해요. PostgreSQL 16과 pgvector를 설치한 로컬 시험 서버에 이름이 `_test`로 끝나는 빈 DB를 새로 만들고 5432 이외 포트의 접속 주소를 `TEST_DATABASE_URL`에 지정해요. [빈 DB 확인과 가상 원 구성](measure.py#L11-L21)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false
unset OPENAI_API_KEY LLM_MODEL_SUPERVISOR EMBEDDING_MODEL
export DATABASE_URL="${TEST_DATABASE_URL:?}" DATA_BACKEND=db
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export AGENT_DESIGN=a
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/사진-23/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
