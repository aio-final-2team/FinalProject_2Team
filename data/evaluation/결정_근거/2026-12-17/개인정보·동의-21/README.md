두 반에 두 필드 표기·합친 표기·빈 목록·읽기 실패 5조건을 대조했어요. 한 반 자료는 다른 반 조회가 404였고, 실패한 자료는 저장 행이 0개였어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["자료 업로드"] --> B["두 이름의 반 목록 합치기"]
  B["두 이름의 반 목록 합치기"] --> C["반 범위별 상세 조회"]
  C["반 범위별 상세 조회"] --> D["읽기 실패 행 삭제 확인"]
```

| 입력 | 저장 반 | 읽기 결과 | 저장 행 | 별빛반·햇님반 조회 |
| --- | --- | --- | --- | --- |
| 괄호 없는 표기 | 별빛반 | 성공 | 1 | 200·404 |
| 괄호 있는 표기 | 별빛반 | 성공 | 1 | 200·404 |
| 두 표기 함께 | 별빛반,햇님반 | 성공 | 1 | 200·200 |
| 반 목록 없음 | 원 전체 | 성공 | 1 | 200·200 |
| 읽기 실패 | 원 전체 | 실패 | 0 | 404·404 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/api/routes/resources.py:126-143` · [원본](result.json) · [입력과 집계 코드](test_p21.py) · 확인 날짜 2026-12-17예요.

두 표기 차이로 다른 반에 보였던 자료 3개와 실패 자료 제거 결정은 각각 아래 변경 기록에 있어요. 이는 과거 기록이며 현재 운영의 잔존 건수는 아니에요. [반 범위 변경 기록](https://github.com/aio-final-2team/FinalProject_2Team/pull/488) · [실패 자료 제거 기록](https://github.com/aio-final-2team/FinalProject_2Team/pull/489) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

같은 원의 별빛반·햇님반 담당 교사와 원장을 사용했어요. 단일 표기는 별빛반 교사, 두 표기를 합친 조건은 원장이 올렸어요. 목록이 없으면 원 전체 공개라는 현재 계약도 확인했어요. 실패 조건은 형식이 맞지 않는 가상 바이트이며 실제 한글 문서를 읽은 시험은 아니에요. 과거에 잘못 저장된 자료 수와 실패 자료의 연결 표 전체는 별도로 집계하지 않았어요. [입력과 집계 코드](test_p21.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-21"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
