선호와 돌봄이 섞인 15건 중 바꿀 값의 순위를 고르게 두면, 최근 10건만 보여 줄 때 30번 중 10번은 교체 대상을 지정할 수 없었어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["가족이 바꿀 값 지정"] --> B["선호와 돌봄을 합쳐 최신순 조회"]
  B --> C["보여 준 목록과 종류 확인"]
  C --> D["교체 대상 번호를 유지하거나 제외"]
```

| 비교 목록 | 선호 누락 | 돌봄 누락 | 교체 대상 누락 | 평균 입력 글자 수 |
| --- | --- | --- | --- | --- |
| 5건 | 10/15 | 10/15 | 20/30 | 437.6 |
| 10건 | 5/15 | 5/15 | 10/30 | 769.8 |
| 전체 15건 | 0/15 | 0/15 | 0/30 | 1,106.3 |

**근거**  A `apps/api/app/modules/memories/memories.py:134-145,209-216`의 조회와 입력 형식, A `apps/api/app/core/memory_rules.py:101-105`의 교체 번호 검사를 썼어요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

같은 보호자와 아이의 가상 선호·돌봄 15건을 하루 간격으로 번갈아 넣었어요. 정답 순위는 종류마다 1～15를 한 번씩 썼어요. DB 조회 상한만 실행 중 바꾸고 사용자 입력 전체를 JSON 글자 수로 셌어요. 번호 자릿수에 따라 길이가 달라질 수 있어요. [측정 코드](measure.py)

교체할 번호를 정확히 아는 대역을 쓰고 검사 뒤 번호가 빠졌는지 확인했어요. 다른 종류의 번호를 제시한 대조군은 90건 모두 거절됐어요. 모델의 기억 판단이나 보호자 확인 뒤 최종 저장은 제외했어요. [측정 코드](measure.py)

[발견] 오래된 항목은 교체 번호를 맞게 제시해도 검사에서 빠져요. 태웅이 같은 종류부터 찾는 안에서 입력 길이와 교체 누락을 다시 확인해요. [측정 코드](measure.py)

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
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/기억-16/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
