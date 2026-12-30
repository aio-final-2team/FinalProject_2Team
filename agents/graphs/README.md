# agents/graphs

STEP 3 단일 요청 처리 흐름과 STEP 4 협업 그래프를 둡니다.

## 알림장 초안 (`daily_note.py`)

- 입구 함수: `draft_daily_notes(payload, writer=None, checker=None)` — 입력·출력은 API 설계 문서 v0.4 3.19, 흐름은 `Docs/Step2/알림장_에이전트_흐름.md`
- 반 공통 줄(`day`·`supplies`·`meal`)과 돌봄 줄(`medication`·`pickup`)은 코드가 만들고, 자료 AI는 아이 메모 줄·돌봄 외 보호자 요청 줄만 써요. 다른 아이 이름·요청 누락은 코드가, 나머지는 검사 AI가 봐요
- AI에 글을 보내는 곳은 `agents/ask.py` 한 곳이에요. 새 자리는 거기 표(`SITES`)에 한 줄 적고 `ask("자리 이름", 지시문, 자료, about)`로 불러요. 모델은 `agents/llm.py`의 `OpenAIModel`이에요(`.env`의 `OPENAI_API_KEY`, `LLM_MODEL_DOCUMENT`·`LLM_MODEL_CHECKER`). `openai` 패키지가 필요해요
- 아이 줄이 비었는데 코드 돌봄 줄(`source.type=request`)이 있으면, 검사 AI가 한 번이라도 다른 내용이 있다고 판단한 경우 최대 두 번 다시 묻고 비어 있으면 선생님 확인으로 넘겨요. 코드(`memo_beyond_care`)만 의심하면 한 번 다시 묻고, 그래도 비어 있으면 넘어가요. 둘 다 없다고 보면 다시 쓰지 않고 넘어가되, 메모가 아이 줄에 안 들어갔다는 확인(`care_memo_only`)을 하나 남겨 선생님이 보게 해요(T38 V2-07: 검사 AI가 두 번 다 잘못 읽어도 관찰이 말없이 빠지지 않게). 앞선 검사 AI 답은 코드도 의심할 때만 기억해요.
- 시험: `PYTHONPATH=apps/api:. pytest tests/unit/test_daily_note_graph.py` (가짜 모델)
- 함정 평가: `PYTHONPATH=apps/api:. python tools/eval_daily_note.py --model echo` (모델 없는 기준선) · `--model openai --out <파일>`

## 요청 협업 뼈대 (`request_collaboration.py`)

- `REQUEST_AGENT=app.modules.requests.graph_agent:run_request`와 `REQUEST_COLLAB_GRAPH=1`을 함께 설정하면 새 그래프를 고릅니다. 기본은 기존 요청 그래프입니다.
- 감독이 요청 유형을 나누고, 문의·민원은 `Send`로 자료 검색과 기억 읽기를 동시에 시작합니다. 합친 뒤 자료 쓰기와 검사를 거쳐, 검사 실패는 최대 두 번 자료로 돌려보냅니다. 카드 뒤에는 기존 `interrupt`로 사람 결정을 기다립니다.
- 카드 저장은 기존 함수를 쓰고, 문의의 검색·기억 읽기·쓰기·검사는 새 노드에서 실행합니다. 초안·자료 조각·기억 내용은 체크포인트 대신 그래프 한 번 실행하는 동안 지역 변수에 둡니다.

2단계에서는 문의의 자료 검색·기억 읽기·자료 쓰기·검사를 실제 함수에 연결했습니다. 새 그래프가 만든 답을 카드 저장에 넘겨 같은 모델을 두 번 부르지 않습니다. 검색·기억·검사 실패는 빈 초안 카드로 넘깁니다. 민원 일반·상담의 기존 카드 처리는 유지합니다.

4단계부터 민원 일반도 통신문·운영 규정과 식단표·일정표의 기재 내용을 찾고 자료·검사 노드를 거칩니다. 긴급·판단 필요 민원은 초안 작성 노드를 건너뛰고 기존처럼 담임·원장 카드로 넘깁니다.

#325 리뷰 반영: 감독이 위험을 먼저 판단하고 긴급·판단 필요면 Send를 건너뜁니다. 예보는 검색 노드에서 한 번만 가져오고, 말투 기억을 못 읽어도 경고를 남기며 초안을 계속 씁니다.
