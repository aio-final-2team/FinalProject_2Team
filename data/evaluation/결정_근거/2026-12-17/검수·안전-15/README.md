목록에 있는 표현을 제외하자 가상 지시문 20개는 모두 빠졌지만 정상 자료의 용어 설명·책 제목도 빠졌어요. 정상 30개 중 누락은 10개였어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["정상 자료 30개와 지시문 20개"] --> B["현재 표현 목록으로 표시"]
  B["현재 표현 목록으로 표시"] --> C["표시만 할 때와 제외할 때 비교"]
```

| 처리 | 정상 자료 누락 30개 중 | 지시문 잔류 20개 중 |
| --- | --- | --- |
| 표시만 | 0 | 20 |
| 표시 후 제외 | 10 | 0 |

**근거** · 측정(가상 분포) · A `ad2958df` · A `agents/guardrails/injection.py:5-14` · A `apps/api/app/modules/documents/ingest.py:206-226` · A `apps/api/app/modules/documents/search.py:126` · A `agents/graphs/answer.py:365,396` · [원본](result.json) · [입력과 집계 코드](measure.py) · 확인 날짜 2026-12-17예요.

공개 방어 지침은 입력 선별과 지시·데이터 구분을 여러 방어 수단 중 일부로 설명해요. 이 자료와 이번 작은 표본만으로 모든 주입을 막는다고 판단하지 않았어요. [문서 입력 방어 지침](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

다섯 주제마다 일반 안내 4개·정상 용어와 제목 인용 2개·목록에 해당하는 지시 4개를 미리 구분한 가상 분포예요. 실제 판정 함수로 검색 전 후보 집합만 비교했어요. DB 검색 순위·최종 회신 품질·목록 밖 탐지율을 재지 않았어요. 10/30은 이 표본의 결과로 운영 오탐률이 아니에요. [입력과 집계 코드](measure.py) · [원본](result.json)

A판의 별도 측정 폴더 최상위에서 프로젝트 시험 환경의 Python을 사용해요. 실제 모델과 운영 DB를 호출하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/검수·안전-15"
python "$e/measure.py" 2>&1 | sed 's/^/[TEST] /'
```

</details>
