떨어진 줄 인용도 같은 조각 안에서 맞으면 인정됐어요. 연속·불연속·틀린 인용 각 10건에서 현재 검사는 오인정과 누락이 모두 0건이었어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["같은 조각 번호"] --> B["인용문 전체 또는 각 줄 일치"]
  B["인용문 전체 또는 각 줄 일치"] --> C["오인정과 누락 집계"]
```

| 검사 | 틀린 인용 인정 10건 중 | 맞는 인용 누락 20건 중 |
| --- | --- | --- |
| 번호만 | 10 | 0 |
| 연속 일치 | 0 | 10 |
| 현재 검사 | 0 | 0 |

**근거** · 측정(가상 분포) · A `ad2958df` · A `agents/graphs/answer.py:177-199` · A `Docs/Step3/T55_AI_보안_가드레일_설계서.md:70` · [원본](result.json) · [입력과 집계 코드](measure.py) · 확인 날짜 2026-12-17예요.



<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

안내 10개마다 연속 인용·중간 줄을 건너뛴 인용·출발 시각을 바꾼 틀린 인용을 만들었어요. 현재 검사는 엄격 모드로 실제 검증 함수를 실행했어요. 번호만 검사와 연속 문자열 검사는 비교용 집계예요. 줄 순서·생략에 따른 문맥 변화·의미의 정확성·다른 분포의 오류율은 확인하지 않았어요. [입력과 집계 코드](measure.py) · [원본](result.json)

A판의 별도 측정 폴더 최상위에서 프로젝트 시험 환경의 Python을 사용해요. 실제 모델과 운영 DB를 호출하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/검수·안전-16"
python "$e/measure.py" 2>&1 | sed 's/^/[TEST] /'
```

</details>
