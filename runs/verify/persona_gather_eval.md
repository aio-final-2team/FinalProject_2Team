# Persona gather 평가 검증

## 50문항 기준 실측 (튜닝 전)

원본 real JSON은 읽기만 했다. fixed와 agent 모두 50문항을 실행했고, 6개 규칙 통과는 fixed 32/50, agent 31/50이었다. Agent 도구 선택은 24/25, gather 평균 호출 수는 gather 실행 문항당 3.88회였다. `E5`는 감독 단계에서 끝나 도구 선택 채점 대상이 아니다.

| 방식 | 6규칙 통과 | 도구 선택 | 평균 gather 호출 | 결과 |
|---|---:|---:|---:|---|
| fixed | 32/50 | 해당 없음 | 0 | `runs/persona-gather-fixed-real-2026-11-30.json` |
| agent | 31/50 | 24/25 | 3.88 | `runs/persona-gather-agent-real-2026-11-30.json` |

도구 선택 분모는 두 기준으로 본다. gather 검색에 진입한 25문항에서는 기대 도구 선택이 **24/25**였다(`gather_summary.tools_needed_called_passed/scored`). 도구 호출을 기대한 전체 26문항에 B4를 포함하면 **24/26**이다. B4는 원비 납부 방법을 묻는 사실 질문이지만 감독 단계에서 `payment` 고정 안내로 닫혀 `tool_calls: []`, `gather_calls: 0`, `rule_checks.tools_needed_called: false`였다. 원본 JSON의 B4 결과에서 확인했다.

## 다른 아이 자료 혼입 집계 범위 (50문항)

50문항 원본 `runs/persona-gather-agent-real-2026-11-30.json`에는 `other_child_data_in_evidence` 집계 키가 없다(결과 행 0/50). 대신 `gather_summary.other_child_scope_violations: 1`이 있는데, 이는 타 아동 도구 범위 위반 지표이며 evidence에 다른 아이 자료가 섞인 건수로 해석할 수 없다.

원본에 저장된 32개 evidence 항목의 `document`, `location`, `quote`에서 계정별 반대편 아이 이름을 스캔했다. 다른 아이 이름 언급은 **0건/32개 evidence 항목, 0/50문항**이었다. 재현은 `python tools/eval_persona_gather_evidence_scope.py`로 가능하다. 저장된 evidence에는 child-specific ID가 없어 ID 대조는 할 수 없으므로, 이 문자열 스캔 결과만으로 다른 아이 자료 전체가 0건이었다고 단정하지 않는다.

## 일곱 문항 원인 분류 (튜닝 전)

| 문항 | 분류 | 근거 |
|---|---|---|
| A1 | (c) 종료 판단 | 일정·행사 도구와 구체 검색어를 썼지만 3라운드 뒤에도 근거를 확보하지 못하고 `no_evidence`로 끝났다. 검색 결과 개수만 보지 말고 질문을 직접 뒷받침하는지 확인하도록 보강했다. |
| D4 | (b) 검색어 | policy·notice를 5회 검색했지만 직접 근거가 없었다. 눈·통학버스 질문의 미해결 사실에 맞춰 검색어를 좁히고 이미 검색한 자료 유형을 반복하지 않게 했다. |
| D5 | (d) 작성·검사 | 간식 근거를 인용했지만 땅콩 알레르기 번호를 잘못 표기했고 답을 비웠다. gather 프롬프트 수정 대상에서 제외했다. |
| E5 | (d) 상위 라우팅 | 감독 단계가 환불을 `payment` 안내로 분류해 gather를 호출하지 않았다. gather 프롬프트 수정 대상에서 제외했다. |
| B4 | (a) 상위 라우팅에 의한 도구 미호출 | 사실 질문인데 `payment` 고정 안내로 먼저 끝나 gather 호출이 0회였다. gather가 실행될 때 사실 질문을 먼저 검색하도록 일반 규칙을 추가했지만, 이 경로 자체는 프롬프트만으로 바뀌지 않는다. |
| G2 | (a)/(c) 자료 유형 선택·반복 | 9회 호출 중 schedule은 한 번도 부르지 않고 menu·notice를 반복했다. 복합 질문의 각 사실에 맞는 유형을 먼저 고르고 미해결 질문을 우선하도록 보강했다. |
| G3 | (a) 도구 선택 | 일반적인 귀가 변경 절차 질문에 기존 요청 조회용 `care`를 호출해 ValueError를 받았다. 새 요청 절차는 documents에서 찾고 `care`는 제출된 요청의 상태 확인에만 쓰도록 보강했다. |

Agent만 통과한 A4는 자료에서 확인되지 않은 픽업 가능 여부를 덧붙인 작성 문제였고, H3는 서로 다른 방학 날짜 자료를 함께 찾아 충돌을 확인한 경우였다. A4 작성 문제는 gather 프롬프트에서 다루지 않았다. H3에서 보인 충돌 확인은 일반적인 직접 근거·미해결 사실 확인 규칙으로 뒷받침한다.

## 변경

- **gather.md v0.3은 실험만 하고 이 PR에 넣지 않았다(보류).** 아래 7문항 1회 재측정에서 D4는 좋아졌지만 B4·G3가 나빠져 효과를 판단할 수 없었다. 시험한 v0.3 규칙(요지): 사실 질문은 최소 한 번 검색하고, 복합 질문은 필요한 자료 유형을 먼저 나눠 검색하며, 결과 개수 대신 직접 근거로 종료 여부를 판단한다. 미해결 질문을 우선하고 반복 호출을 줄인다. `care`는 제출된 요청·상태 조회에 한정하고, 도구 이름·인자는 실제 `tools` 스펙을 따르도록 명시했다. 발표 뒤 반복 측정과 함께 다시 본다.
- 평가 코드의 `other_child_data_in_evidence` 집계는 타 아동 이름 또는 evidence의 child-specific ID를 검사한다. 다만 이 50문항 JSON은 이전 형식으로 저장되어 있어 해당 결과별 집계 필드가 없고, `other_child_scope_violations`만 남아 있다. 이 두 지표는 서로 다른 의미다.
- `--max-api-calls`를 추가해 재측정에서 OpenAI 요청 60회 상한을 실행 코드에서 강제한다. 한도에 도달하면 추가 요청을 보내지 않는다.

## 일곱 문항 전후 (v0.3 실험, 미반영)

| 문항 | 튜닝 전 호출 | 튜닝 전 6규칙 | 튜닝 후 호출 | 튜닝 후 6규칙 | 튜닝 후 judge |
|---|---:|---:|---:|---:|---|
| A1 | 4 | 5/6 | 4 | 5/6 | 오류 — 여전히 근거 없음 |
| D4 | 5 | 5/6 | 3 | 6/6 | 정상 |
| D5 | 4 | 4/6 | 4 | 5/6 | 오류 — 관련 자료는 evidence에 있으나 답을 비움 |
| E5 | 0 | 5/6 | 0 | 5/6 | 오류 — 감독 라우팅 문제 지속 |
| B4 | 0 | 6/6 | 3 | 5/6 | 정상 — 도구를 찾아 안내했으나 실제 경로가 기대 범위와 다름 |
| G2 | 9 | 5/6 | 8 | 5/6 | 오류 — schedule 미호출, 다음 주 식단을 답함 |
| G3 | 7 | 6/6 | 4 | 5/6 | 오류 — care 거부는 없어졌지만 근거에 없는 날짜·절차를 안내 |

한 번 측정한 결과라 모델 출력은 흔들릴 수 있다. 재측정에서 B4는 gather가 실행되어 정책 자료를 3회 찾았지만 결과 경로는 이전과 달랐다. G3는 잘못된 `care` 호출이 사라졌다. G2는 여전히 schedule 유형을 선택하지 않았고, A1·D5는 근거 처리 문제가 남았다.

## v0.3 실험 실측 (미반영)

- 결과 JSON: `runs/persona-gather-agent-v03-7q-2026-11-30.json`
- agent 7문항, 도구 호출 26회(전체 문항 평균 3.71회, gather 실행 6문항 평균 4.33회), fallback 0.
- 도구 선택 5/6, 거부된 도구 호출 0, 다른 아이 자료가 evidence에 섞인 건수 0. 이 수치는 **7문항 v0.3 실험**의 `gather_summary.other_child_data_in_evidence`이며, 50문항 결과가 아니다.
- 실제 OpenAI 요청 50회 / 상한 60회. 이 7문항 재측정 외에는 real API 호출을 하지 않았다.

## 검증

- 대상 단위 시험: 17 passed.
- 전체 단위 시험: 671 passed, 기존 macOS 전용 backup/deploy 시험 6개만 deselect.
- Ruff: `tools/eval_persona.py`, `tests/unit/test_eval_persona.py` 통과.
- `bash -n tools/run_persona_eval.sh`, 평가 JSON 파싱, `git diff --check` 통과.

## 재현 명령

```bash
LANGSMITH_TRACING=false HF_HOME=/private/tmp/hf-bge-m3 PERSONA_EMBEDDING=1 \
  .venv/bin/dotenv -f /Users/son/Downloads/최종프로젝트_유치온/FinalProject_2Team/.env run -- \
  bash tools/run_persona_eval.sh --model real --gather agent \
  --only A1,D4,D5,E5,B4,G2,G3 --repeat 1 --max-api-calls 60 \
  --out /private/tmp/persona-gather-agent-tuned.json
```
