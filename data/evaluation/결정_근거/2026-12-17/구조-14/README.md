선점 5분일 때 중단 30건 모두 중복 없이 복구됐고, 재전달까지 평균 445초였어요. 1분과 10분도 중복 수는 같았어요. [결과](results.json)

```mermaid
flowchart LR
  A["한 글에 문의 두 개"] --> B["첫 문의 카드 저장"]
  B --> C["둘째 문의 저장 직전 중단"]
  C --> D["5분마다 만료 확인"]
  D --> E["둘째 문의만 재전달"]
  E --> F["지난 결과 거절과 카드 수 확인"]
```

| 선점 시간 | 복구 | 재전달까지 최소·평균·최대 초 | 지난 결과 거절 | 중복 사건 |
| --- | ---: | ---: | ---: | ---: |
| 1분 | 30/30 | 60 · 205 · 350 | 30 | 0 |
| 5분 | 30/30 | 300 · 445 · 590 | 30 | 0 |
| 10분 | 30/30 | 600 · 745 · 890 | 30 | 0 |

**근거**  A `apps/api/app/worker.py:22`의 점검 간격은 300초예요. A `apps/api/app/modules/orchestration/entry.py:229-232,254-271,487-532`에서 선점하고 만료된 배정을 찾아요. A `apps/api/app/modules/orchestration/recovery.py:20-47`과 `apps/api/app/modules/orchestration/store.py:71-76,132-141`에서 선점 번호와 저장 조건을 확인해요. 표의 원본은 [결과의 summary와 cases](results.json)예요.

<details>
<summary>중단 시점과 중복 판정</summary>

- 가상 문의 두 개 중 첫 카드는 저장하고 둘째 저장만 건너뛰었어요. 둘째 선점 시작을 0초로 두고 첫 점검까지 0초부터 290초까지 10초 간격으로 달리했어요. 이후 300초마다 점검 함수에 시각을 넣었어요. 선점 간격은 실행 중에만 바꿨어요. [시험 코드](measure.py#L39-L75)
- 표의 시간은 선점 시작부터 처음 재전달을 요청한 점검까지의 모의 경과 시간이에요. 전송 함수는 호출만 기록하고 같은 시각에 다시 점검했어요. 지난 선점 결과의 저장을 시도한 뒤 새 배정을 두 번 실행했어요. 실제 대기열 지연과 작성 시간은 제외했어요. [시험 코드](measure.py#L49-L81)
- 두 항목이 완료되고 시도 번호가 1과 2이며 첫 카드가 유지되고 카드·검토·완료 이력이 각각 두 건 이상이면 복구로 셌어요. 두 건 초과, 재전달 두 번 이상 또는 첫 항목 재시도는 중복으로 셌어요. 초안은 직접 작성 카드로 고정했어요. [시험 코드](measure.py#L39-L101)
- 1분 설정은 중단 때 더 빨랐어요. 정상 작업이 1분을 넘어 진행되는 경우와 재전달 자체의 실패는 시험하지 않아 적절한 선점 시간을 확정할 수 없어요. [시험 조건](measure.py#L39-L75)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 프로젝트의 Python 3.12 시험 환경으로 실행해요. PostgreSQL 16과 pgvector를 쓴 별도 시험 서버에 빈 DB를 새로 만들고, 5432 이외 포트의 로컬 접속 주소를 `TEST_DATABASE_URL`에 지정해요. DB 이름은 `_test`로 끝나야 해요. [빈 DB 검사와 가상 자료 준비](measure.py#L11-L21)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false
unset OPENAI_API_KEY LLM_MODEL_SUPERVISOR EMBEDDING_MODEL
export DATABASE_URL="${TEST_DATABASE_URL:?}" DATA_BACKEND=db
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python data/evaluation/결정_근거/2026-12-17/구조-14/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
