검토 200건을 모두 읽는 데 20건씩은 10번, 100건씩은 2번 요청했어요. 첫 쪽은 20건씩 읽을 때 가장 빨랐어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["담임 검토함"] --> B["반과 검토 종류 선택"]
  B --> C["첫 쪽을 읽어요"]
  C --> D["200건을 다 읽을 때까지 다음 쪽 요청"]
```

| 한 쪽 | 요청 수 | 첫 쪽 중앙값(ms) | 첫 쪽 본문(바이트) | 전체 시간 중앙값(ms) |
| --- | --- | --- | --- | --- |
| 10건 | 20 | 153.075 | 3,222 | 2,673.185 |
| 20건 | 10 | 108.617 | 6,402 | 1,153.848 |
| 100건 | 2 | 115.537 | 31,843 | 246.453 |

**근거**  A `apps/api/app/api/routes/agent_reviews.py:26-30`에서 기본 20건과 상한 100건을 정해요. A `apps/api/app/modules/orchestration/review_actions.py:158-181`에서 검토 대상의 권한과 상태를 먼저 확인한 뒤 쪽을 나눠요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

가상 담임의 같은 반 보충 요청 200건을 만들었어요. 크기를 생략하면 20건이 왔고 101건 요청은 422였어요. 10·20·100건 순서를 한 칸씩 돌려 조건마다 세 번 읽었어요. 매번 중복과 누락 없이 번호 200개가 일치했어요. [측정 코드](measure.py)

서버 안에서 시험용 클라이언트가 응답을 받기까지 걸린 시간을 합했어요. 처음 한 번씩 받는 본문 크기는 첫 반복 기준이에요. 외부 통신과 화면 그리기는 제외했어요. 첫 쪽 시간 차이만으로 운영 환경에서 같은 순서가 나온다고 볼 수 없어요. [측정 코드](measure.py)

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
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/화면-16/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
