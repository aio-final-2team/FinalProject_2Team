업무 표 쓰기 검사에서 허용 10건은 모두 통과했고, 금지 10건 중 8건을 찾았어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["업무 표 저장 명령"] --> B["표 담당과 예외 명령 대조"]
  B --> C["허용인데 경고했나요?"]
  B --> D["금지인데 놓쳤나요?"]
```

| 정답 | 예시 수 | 경고 | 통과 | 오판 |
| --- | --- | --- | --- | --- |
| 허용 | 10 | 0 | 10 | 0 |
| 금지 | 10 | 8 | 2 | 2 |

**근거**  A `tests/unit/test_a_ownership.py:11-57,93-135`의 표 담당 목록과 예외 횟수, 문자열 검사 함수를 그대로 호출했어요. [실행별 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

허용은 주인 모듈의 쓰기 7건과 기존 예외 3건이에요. 금지에는 다른 담당의 쓰기, 별도 제한 함수, 예외 명령·함수·횟수 위반, 표기 변형을 넣었어요. 한 예시에서 한 번이라도 경고하면 탐지로 셌어요. SQL을 실행하지 않았어요. [측정 코드](measure.py)

[발견] 갱신 명령과 표 이름 사이에 주석이나 ONLY가 있는 두 예시는 놓쳤어요. 등록된 표의 정적 문자열 20건에 한정한 결과예요. 제외 모듈과 실행 중 조립한 문장은 검사하지 않았어요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 시험 환경으로 실행해요. [입력과 실행 조건](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false
unset OPENAI_API_KEY LLM_MODEL_SUPERVISOR EMBEDDING_MODEL
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/구조-22/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
