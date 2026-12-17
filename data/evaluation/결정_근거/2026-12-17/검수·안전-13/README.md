핵심 사유가 뒤에 있는 문장은 짧게 자르면 사유가 빠졌어요. 위치를 달리한 가상 문장 30개에서 누락은 80자 20건, 160자 10건이었어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["판단 사유 5개"] --> B["앞 문장 길이 6가지"]
  B["앞 문장 길이 6가지"] --> C["공백 정리와 민감정보 가리기"]
  C["공백 정리와 민감정보 가리기"] --> D["길이별 사유 잔존 비교"]
```

| 앞 문장 반복 수 | 문장 수 | 80자 누락 | 160자 누락 |
| --- | --- | --- | --- |
| 0·2 | 10 | 0 | 0 |
| 4·6 | 10 | 10 | 0 |
| 8·10 | 10 | 10 | 10 |

**근거** · 측정(가상 분포) · A `ad2958df` · A `apps/api/app/modules/requests/supervisor.py:19,67-69` · [원본](result.json) · [입력과 집계 코드](measure.py) · 확인 날짜 2026-12-17예요.



<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

핵심 문구 5개에 앞 문장 반복 수 0·2·4·6·8·10을 적용한 가상 분포예요. 현재 제품 함수를 실행하되 길이 상수만 대역으로 80·160으로 바꿨어요. 문구 전체가 남지 않으면 누락으로 셌어요. 운영 누락률·교사 선호·읽는 시간은 측정하지 않았고 160자가 최적이라는 뜻도 아니에요. [입력과 집계 코드](measure.py) · [원본](result.json)

A판의 별도 측정 폴더 최상위에서 프로젝트 시험 환경의 Python을 사용해요. 실제 모델과 운영 DB를 호출하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/검수·안전-13"
python "$e/measure.py" 2>&1 | sed 's/^/[TEST] /'
```

</details>
