A의 가상 자료에서 동의를 제거하면 사진 제안은 403·제공 함수 호출 0회였어요. 등록 음성은 동의 유무 모두 202·작업 등록 1회였어요. 열린 변경안의 동작은 재지 않았어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["가상 사진·등록 음성"] --> B["동의 유지와 제거"]
  B["동의 유지와 제거"] --> C["접수 응답 비교"]
  C["접수 응답 비교"] --> D["제공 함수·작업 등록 대역 집계"]
```

| 가상 기능 | 동의 기록 | HTTP 응답 | 사진 함수 대역·음성 작업 등록 |
| --- | --- | --- | --- |
| 사진 제안 | 유지 | 200 | 1 |
| 사진 제안 | 제거 | 403 | 0 |
| 상담 음성 | 유지 | 202 | 1 |
| 상담 음성 | 제거 | 202 | 1 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/core/note_activities.py:117-121` · A `apps/api/app/core/consultation_notes.py:38-58` · A `apps/api/app/api/routes/consultation_notes.py:16-29` · [원본](result.json) · [입력과 집계 코드](test_p26.py) · 확인 날짜 2026-12-17예요.

2026-12-17에 확인한 변경안은 열려 있고 최신 판은 `0cd411c1`이에요. A에서는 여전히 가상 전용 조건이 있어요. 변경안의 동의 검사 설명을 A의 실행 결과로 취급하지 않았어요. [가상 전용 조건 변경안](https://github.com/aio-final-2team/FinalProject_2Team/pull/531) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

가상 저장소 모드에서 현재 판의 요청 교사 AI 처리 동의 행 하나를 제거한 시험이에요. 동의 철회 화면이나 실제 철회 API를 실행한 결과는 아니에요. 사진 제공 함수는 대역으로, 음성은 비동기 작업 등록만 대역으로 세었어요. 실제 외부 호출은 0회이며 음성이 외부로 전송됐다는 뜻은 아니에요. 실제 원·미등록 음성·열린 변경안의 최신 판은 실행하지 않았어요. [입력과 집계 코드](test_p26.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-26"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
