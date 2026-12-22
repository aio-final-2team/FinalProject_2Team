댓글 10조합에서 다른 원 조회 4건은 원 이름으로 표시됐고, 삭제 가능 표시는 작성자와 게시글 소속 원장에게만 4건 나왔어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["동네 게시글"] --> B["댓글 원과 조회 원 비교"]
  B["댓글 원과 조회 원 비교"] --> C["표시 이름과 삭제 가능 여부"]
```

| 댓글 원 | 조회자 | 이름 표시 | 삭제 가능 |
| --- | --- | --- | --- |
| 가람 | 작성자 | 가명 | 가능 |
| 가람 | 가람 보호자 | 가명 | 불가 |
| 가람 | 누리 보호자 | 가람 학부모 | 불가 |
| 가람 | 가람 원장 | 가명 | 가능 |
| 가람 | 누리 원장 | 가람 학부모 | 불가 |
| 누리 | 작성자 | 가명 | 가능 |
| 누리 | 가람 보호자 | 누리 학부모 | 불가 |
| 누리 | 누리 보호자 | 가명 | 불가 |
| 누리 | 가람 원장 | 누리 학부모 | 가능 |
| 누리 | 누리 원장 | 가명 | 불가 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/core/feed.py:70-72,82-89` · A `Docs/Step2/선택기능_화면_연결_안내.md:125-136` · [원본](result.json) · [입력과 집계 코드](measure.py) · 확인 날짜 2026-12-17예요.

공개 권한 지침은 요청마다 권한을 확인하라고 설명해요. 이 자료는 권한 확인의 일반 근거이며, 이름 표시와 원장 삭제 권한이라는 제품 선택을 정해 주지는 않아요. [권한 지침](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

게시글은 가람 원 하나로 고정했어요. 댓글 응답을 만드는 함수와 삭제 권한 판정 함수를 직접 대조했어요. 실제 삭제 HTTP 요청과 게시글 접근 권한 전체를 확인한 결과는 아니에요. [입력과 집계 코드](measure.py) · [원본](result.json)

A판의 별도 측정 폴더 최상위에서 프로젝트 시험 환경의 Python을 사용해요. 실제 모델과 운영 DB를 호출하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-19"
python "$e/measure.py" 2>&1 | sed 's/^/[TEST] /'
```

</details>
