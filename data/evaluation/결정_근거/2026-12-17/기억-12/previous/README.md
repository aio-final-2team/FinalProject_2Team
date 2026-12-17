대화 1,000개를 한 질문으로 넘기니 작성 직전 입력은 26,837자였고, 최신 정정은 11번 모두 남았어요. [대화별 결과](results.json)

```mermaid
flowchart LR
    A["교사와 보호자의 대화"] --> B["마지막 보호자 글까지 조회"]
    B --> C["줄바꿈으로 이어 붙이기"]
    C --> D["민감한 표현 가리기"]
    D --> E["고정한 안내 자료 한 건 더하기"]
    E --> F["첫 작성 직전에 글자 수와 시간 기록"]
```

| 대화 수 | 이어 붙인 글자 수 | 작성용 본문 JSON 글자 수 | 지시문 포함 글자 수 | 조회·연결 중앙값(ms) | 조회 시작부터 작성 입력 준비까지 중앙값(ms) | 최신 정정 포함 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 217 | 526 | 5,057 | 37.7895 | 49.7978 | 11/11 |
| 100 | 2,107 | 2,506 | 7,037 | 41.5875 | 101.4828 | 11/11 |
| 1,000 | 21,007 | 22,306 | 26,837 | 167.7688 | 355.8204 | 11/11 |

**근거** A `apps/api/app/modules/requests/ports.py:25-30`에서 요청별 글을 순서대로 읽고 `apps/api/app/modules/requests/redraft.py:24-31`에서 보호자 입력 번호까지 이어요. A `apps/api/app/modules/documents/reply_service.py:72-76,174-191`에서 질문 범위가 지정되면 해당 부분을 골라요. 표는 범위를 지정하지 않은 조건이에요. [33회 원본](results.json)

<details>
<summary>어디까지 잰 시간인가요?</summary>

교사와 보호자가 등원 시간을 번갈아 묻고 안내한 가상 대화예요. 마지막은 모레 시각을 묻는 정정으로 고정했어요. 번호와 줄바꿈도 글자 수에 들어가요. [가상 대화](measure.py)

크기별 예열 1회 뒤 11회씩 재고, 매번 원문 전체와 조회 순서가 일치하는지 확인했어요. 작성용 본문에 고정 지시문 4,531자를 더했어요. 시간은 각 구간에 대해 따로 중앙값을 구했어요. A `agents/graphs/answer.py:159-164,372-396` · [반복값](results.json)

조회·연결, 본문 가리기, 고정한 자료 한 건으로 작성 입력을 만드는 구간만 실행했어요. 검색과 배정, 모델 응답 대기와 답 정확도는 포함하지 않았어요. 서버 부하에 따른 흔들림이 있어 이 값만으로 대화 상한을 정하기 어려워요. [측정 구간](measure.py) · [반복별 시간](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 최상위에서 Python 3.12 비교 환경을 써요. 비교용 DB에서 임시 표만 쓰고 연결을 닫을 때 되돌려요. A `tools/eval_compare/env.py:189-196` [실행 코드](measure.py) · [원본 결과](results.json)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python3 data/evaluation/결정_근거/2026-12-17/기억-12/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
