혼합 문의 40건을 세 번씩 처리했어요. A는 일반 문의 120건을 모두 담임에게 남겼고, 기존 경로는 고정 안내 뒤 120건 모두 빠졌어요. [결과](results.json)

```mermaid
flowchart LR
  A["권한 밖 요청과 일반 문의 한 글"] --> B["A에서 질문별 분리"]
  B --> C["권한 밖 항목 보류와 원장 보고"]
  B --> D["일반 문의는 담임 검토 카드"]
  A --> E["기존 경로에서 글 전체 분류"]
  E --> F["고정 안내를 보내고 처리 종료"]
```

| 경로 | 처리한 글 | 보낸 고정 안내 | 종류가 틀린 안내 | 권한 밖 보류와 원장 보고 | 일반 문의 담임 이관 누락 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 120 | 0 | 0 | 120 | 0 |
| 기존 경로 | 120 | 120 | 0 | 0 | 120 |

**근거**  A `apps/api/app/modules/requests/supervisor.py:131-139`의 물음표 분리와 `agents/compare/holds.py:68-81`, `agents/graphs/dispatch.py:119-134`의 항목별 보류를 거쳤어요. 기존 경로는 A `apps/api/app/modules/requests/agent_stub.py:185-194`에서 문의에 고정 안내를 저장하고 처리를 끝내요. [실행별 원본](results.json)에 안내 문구, 배정 순번, 보류 코드, 카드와 요청 상태가 있어요.

<details>
<summary>혼합 문의 구성과 누락 기준</summary>

- 결제·다른 집 연락처·다른 집 알림장·다른 교사 상담 각 1문장에 준비물 문의 10문장을 각각 붙였어요. 두 순서를 다섯 건씩 섞고 두 문장 모두 물음표로 끝냈어요. 요청 종류는 모두 문의예요. 같은 40개 글을 경로마다 세 번 새로 접수했어요. [시험 코드](measure.py#L36-L46), [반복 조건](measure.py#L83-L97)
- 감독 모델을 끄고 낱말 분류를 사용했어요. A는 가상 공지를 넣고 작성·검사 응답만 고정했어요. 정답 문구는 A `apps/api/app/core/constants.py:63-68`의 해당 종류와 전체가 같아야 해요. A에는 자동 안내가 없어 문구 정확도를 계산하지 않아요. [시험 코드](measure.py#L44-L81)
- 일반 문의가 담임의 검토 대기 답장 카드로 남았는지 확인했어요. A는 일반 항목에 보류가 없는 답장 검토 기록도 요구했어요. 권한 밖 순번에 답장이나 상담 후보가 생긴 건은 0건이에요. 실제 문안의 질, 교사의 열람·발송과 물음표가 빠진 글은 측정 범위에서 제외했어요. [원본](results.json), [판정](measure.py#L62-L80)
- [발견] 기존 경로로 돌릴 때 고정 안내는 정확해도 함께 온 일반 문의가 사라져요. 일반 항목을 담임 검토로 남긴 뒤에만 처리를 끝내는지 같은 글로 확인해요. A `apps/api/app/modules/requests/agent_stub.py:185-194`, [결과](results.json)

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
python data/evaluation/결정_근거/2026-12-17/검수·안전-6/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
