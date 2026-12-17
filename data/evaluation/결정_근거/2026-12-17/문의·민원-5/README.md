부분 답 20건 모두 물통 근거가 맞고 못 답한 항목을 문안에 표시했어요. H3 보류는 무근거와 충돌에서만 각 20건 생겼어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["두 가지를 물은 문의"] --> B["근거 확인"]
  B --> C["부분 답은 확인한 사실과 미확인 항목을 표시"]
  B --> D["무근거나 충돌이면 H3 보류"]
  C --> E["담임 검토"]
  D --> E
```

| 작성 응답 | 건수 | 물통 답과 인용 일치 | 미확인 항목 표시 | 빈 문안 | H3 보류 |
| --- | --- | --- | --- | --- | --- |
| 부분 답 | 20 | 20/20 | 20 | 0 | 0 |
| 무근거 | 20 | 답한 항목 없음 | 0 | 20 | 20 |
| 충돌 | 20 | 답한 항목 없음 | 0 | 20 | 20 |

**근거**  A `agents/graphs/answer.py:241-272`에서 부분 답의 사실과 미확인 항목을 합쳐요. A `agents/compare/holds.py:41-49`와 저장된 배정 상태 및 미해제 H3 기록을 대조했어요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

가상 나들이 공지에 준비물은 물통이라고 적었어요. 출발 시각·도착 시각·점심 메뉴·견학 장소·옷차림 중 하나를 붙이고 끝맺음 네 가지를 조합했어요. 작성과 검사는 대역으로 고정했어요. 충돌과 무근거는 작성 대역이 해당 신호를 냈을 때의 결과예요. [측정 코드](measure.py)

담임 대기 카드는 60건 모두 남았어요. 부분 답 20건은 미확인 항목을 따로 보류하지 않았어요. 배정은 완료되고 문안에 선생님 확인 안내가 남아요. 인용은 카드에 저장된 구절과 가상 공지 문구가 정확히 같고 답에 물통이 있어야 일치로 셌어요. 실제 모델의 충돌 탐지나 민원 자료 제한은 이 시험에서 재지 않았어요. [측정 코드](measure.py)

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
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/문의·민원-5/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
