첫 답장 승인 전에 보호자 글을 추가했어요. A는 60건 모두 새 답장 카드를 만들고 옛 승인을 막았어요. 기존 경로는 60건 모두 옛 승인을 받아들였어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["준비물 문의"] --> B["상담도 함께 부탁"]
  A --> C["첫 승인 전 추가 글"]
  B --> D["답장과 상담 검토가 각각 남았나요?"]
  C --> E["새 글 반영과 옛 카드 승인 여부 확인"]
```

| 경로 | 혼합 글 중 상담 검토 누락 | 추가 글 뒤 카드 갱신 누락 | 옛 승인 성공 | 옛 승인 거절 |
| --- | --- | --- | --- | --- |
| A | 0/60 | 0/60 | 0/60 | 60/60 |
| 기존 경로 | 60/60 | 60/60 | 60/60 | 0/60 |

**근거**  A `apps/api/app/modules/requests/supervisor.py:88-139`에서 원문 순서와 범위를 대조해요. A `agents/graphs/dispatch.py:52-61`에서 주 업무와 추가 업무의 검토를 저장해요. A `apps/api/app/modules/requests/requests.py:418-480`에서 보호자가 글을 추가했을 때 카드 처리 방식이 갈려요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

준비물 질문 5개에 상담 부탁 6개 또는 추가 문의 6개를 붙여 각각 30건을 만들었어요. 두 경로에 두 번씩 새로 접수했어요. 첫 문의의 답장 대기 카드는 모두 확인했어요. 혼합 글은 상담 후보나 보충 요청이 따로 남아야 두 업무를 받은 것으로 셌어요. A는 모두 상담 후보 검토가 남았어요. [측정 코드](measure.py)

혼합 글의 A 감독에게는 정답에 맞춘 두 원문 인용을 줬어요. A의 답장 작성과 검사도 대역을 썼고 기존 경로는 기본 모의 초안을 썼어요. 분류 정확도나 답장 품질은 재지 않았어요. 상담 내용이 원문에 남아 있어도 별도 검토가 없으면 누락이에요. [측정 코드](measure.py)

추가 글은 아직 한 번도 승인하지 않은 답장에 넣었어요. 추가 메시지에 연결된 새 대기 카드가 생기거나 옛 카드의 판 번호가 올라야 갱신으로 셌어요. 옛 카드 번호와 최초 판으로 승인을 요청하고 승인 기록과 대조했어요. A는 409, 기존 경로는 200이었어요. 처음 보낸 답장 뒤 다시 묻는 경우는 제외했어요. [측정 코드](measure.py)

[발견] 기존 경로에서 처음 승인하기 전 추가한 글이 있어도 기존 초안이 승인됐어요. 태웅이 추가 글 시점에 판 번호를 올리고 옛 승인 요청을 거절하는지 확인해요. [측정 코드](measure.py)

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
export ANSWER_WRITER=stub
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/문의·민원-6/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
