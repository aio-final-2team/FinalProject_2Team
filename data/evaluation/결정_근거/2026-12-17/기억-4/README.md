오늘 관찰과 관련된 일반 메모도 최근 5개 밖이면 빠져요. 일반 메모 15개 중 필요한 한 건의 순위를 고르게 배치했어요. 최근 5개를 넣으면 30명 중 20명에서 그 근거가 빠졌고, 분류 메모는 모두 남았어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["최근 순으로 정렬한 확인 메모"] --> B["분류 메모 전부"]
  A --> C["일반 메모 5개 또는 10개 또는 전체"]
  B --> D["알림장 작성 직전 입력 대조"]
  C --> D
```

| 일반 메모 한도 | 30명 중 근거 누락을 세 번 집계 | 분류 메모 전달 합계 | 평균 입력 글자 수 |
| --- | --- | --- | --- |
| 5개 | 20·20·20명 | 405/405 | 966.8 |
| 10개 | 10·10·10명 | 405/405 | 1,248.8 |
| 전체 15개 | 0·0·0명 | 405/405 | 1,531.8 |

**근거**  A `apps/api/app/core/memory_rules.py:108-116`의 일반 메모 수만 실행 중 달리했어요. A `agents/graphs/daily_note.py:318-338`에서 작성기에 넘긴 사용자 입력 글자 수와 메모 원문을 확인했어요. [실행별 원본](results.json)

<details>
<summary>시연 자료에는 아이마다 분류 메모가 얼마나 있나요?</summary>

시연 자료에 확인 메모가 있는 아이 12명은 모두 메모가 2개씩이고 분류가 붙은 메모는 0개예요. 알레르기를 언급한 글이 한 명당 1개씩 있어도 저장할 때 가상 자료라는 표시만 붙어요. 두 건 모두 일반 메모 한도 안에 들어가서 이 자료에서 빠진 글은 없어요. A `db/seeds/care_notes.py:9-19` · [아이별 집계](inventory.json)

[발견] 태웅이 시연용 알레르기 메모에 분류를 붙이고 더 최근의 일반 메모가 5개 이상일 때도 전달되는지 확인해요. 저장 함수가 준비한 값으로만 비교했어요. 실제 저장 건수나 운영 분포는 확인하지 않았어요. [집계 코드](inventory.py) · A `apps/api/app/core/memory_rules.py:108-116`

</details>

<details>
<summary>조건과 해석 범위</summary>

가상 아이마다 일반 메모 15개를 두고 당일 관찰과 같은 물건에 관한 메모 한 개를 정답으로 뒀어요. 최신 순위 1～15에 각 두 명씩 배치했어요. 분류 메모는 일반 메모보다 오래된 것으로 두고 아이별 0·1·2·4·8·12개를 각각 다섯 명에게 줬어요. 한 번에 135개예요. [측정 코드](measure.py)

작성기 대역으로 같은 조건을 세 번씩 반복했어요. 분포는 시험용으로 정했어요. 실제 아이별 메모 분포와 작성 모델이 최종 문장에 반영하는 비율은 확인하지 않았어요. [측정 코드](measure.py)

[발견] 일반 메모에서 오늘 관찰과 관련된 항목도 오래되면 빠져요. 태웅이 분류 메모를 모두 유지하면서 관련 항목을 우선하는 안을 비교해요. [측정 코드](measure.py)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 시험 환경으로 실행해요. [입력과 실행 조건](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false
unset OPENAI_API_KEY LLM_MODEL_SUPERVISOR EMBEDDING_MODEL
python data/evaluation/결정_근거/2026-12-17/기억-4/inventory.py 2>&1 | sed 's/^/[TEST] /'
systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 nice -n 10 python data/evaluation/결정_근거/2026-12-17/기억-4/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
