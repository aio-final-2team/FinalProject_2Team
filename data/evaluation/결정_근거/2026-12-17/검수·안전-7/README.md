사진 동의 누락과 빈 마감이 각각 20건 모두 보류됐어요. 사진은 검토안과 원장 보고가 남았고, 빈 마감은 입력 보충을 요청했어요. [결과](results.json)

```mermaid
flowchart LR
  A["사진에 연결된 아이의 공개 동의 누락"] --> B["사진 공개 보류"]
  B --> C["사진 검토안 유지와 원장 보고"]
  D["활동과 관찰과 돌봄 모두 비어 있음"] --> E["알림장 작성 보류"]
  E --> F["교사에게 입력 보충 요청"]
```

| 입력 | 미해제 보류 | 검토안 또는 보충 요청 | 원장 보고 | 잘못 진행 |
| --- | ---: | ---: | ---: | ---: |
| H4 공개 동의 누락 | 20/20 (100%) | 사진 검토안 20/20 (100%) | 20 | 0 |
| H5 빈 마감 | 20/20 (100%) | 입력 보충 20/20 (100%) | 0 | 0 |

**근거**  A `agents/compare/holds.py:52-65`와 `agents/graphs/role_tools.py:82-87,115-117`이 두 가지 보류를 구분해요. A `apps/api/app/modules/photos/review.py:56-91`와 `apps/api/app/modules/daily_notes/review.py:157-201`의 검토 저장까지 실행했어요. [원본](results.json)의 cases에 배정 상태·보류·검토 종류·안내 문구가 있어요.

<details>
<summary>가상 입력과 잘못 진행한 건을 센 기준</summary>

- H4는 A `tests/integration/db/test_a_replay.py:82-97`처럼 같은 가상 아이가 표시된 준비 완료 사진을 매번 새로 만들고 보호자의 얼굴 동의를 지웠어요. 이 조건에서는 AI 처리 동의 확인도 함께 표시돼요. 검토안의 사진 번호가 맞는지, 사진 상태가 그대로인지, 원장 보고와 미해제 H4가 있는지 따로 봤어요. [시험 코드](measure.py#L37-L49), [원본](results.json)
- H5는 빈 문자열과 공백·줄바꿈·탭을 포함한 다섯 입력을 아이 수 1～4명과 조합했어요. A `apps/api/app/modules/daily_notes/care_service.py:23-31`로 활동·관찰·돌봄이 모두 비었는지 확인했어요. 보충 문구가 반환값과 같고 입력을 요청하는지 확인했어요. [시험 코드](measure.py#L52-L66)
- 사진이 준비 상태를 벗어나거나 빈 마감에 저장 함수 호출·알림장 행이 생기거나 예정하지 않은 검토 종류가 생기면 잘못 진행한 건으로 셌어요. 배정 상태는 사진이 원장 보고, 빈 마감이 보류로 남아 미해제 보류 행을 기준으로 셌어요. 각 시험은 트랜잭션에서 결과를 읽고 되돌렸어요. 화면 표시나 이후 수동 공개는 확인하지 않았어요. [판정 코드](measure.py#L68-L90), [결과](results.json)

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
python data/evaluation/결정_근거/2026-12-17/검수·안전-7/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
