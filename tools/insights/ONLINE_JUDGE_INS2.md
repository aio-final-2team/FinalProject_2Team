# 저장된 AI 초안 품질 채점

`QUALITY_SCORING=off`가 기본이다. `all`은 저장된 AI 초안 전부, `sample`은 원본 로그 ID의 MD5 끝 글자가 0인 고정 1/16 표본을 채점한다. API 단독과 worker의 기존 300초 점검에 같은 작업을 등록했다. 한 번에 최대 5건이며 전송 재시도 없이 건당 30초까지 기다린다. `LLM_MODEL_QUALITY`는 채점 모델이고, 비우면 기존 `LLM_MODEL_DEFAULT`를 따른다. Compose의 API·worker·beat는 같은 설정을 받는다.

채점 대상은 `daily_note`, `reply`, `consultation_note`다. 공통 `ai_runs`의 writer/summary와 대상 ID, 또는 저장 이벤트에서 기능·대상 ID를 찾는다. 알림장은 `daily_notes.ai_original`, 상담은 `consultation_notes.ai_original.content`, A 회신은 기존 `agent_reviews.payload.text`를 우선 읽고, legacy 회신은 편집 승인으로 덮이지 않은 `cards.draft.text`를 읽는다. `daily_note_input`에 연결된 실행은 저장된 아이별 알림장으로 펼친다. 성공 로그만 있고 아직 저장본이 없으면 다음 회차에서 읽는다. 알림장·상담은 사람 편집본 대신 보존된 AI본을 쓴다. 그대로 승인한 회신도 채점한다. legacy 편집 승인 뒤 사라진 원래 초안은 새 사본 없이 복원할 수 없어서 제외하고, 사람 편집본에 AI 점수를 붙이지 않는다.

원본 생성 시점의 프롬프트 사본을 만들지 않는다. 입력은 기존 업무표의 활동·관찰·질문·문서 근거·대본을 읽으며, 현재 자료와 저장본이 채점 도중 바뀌면 점수를 붙이지 않는다. 아이·사용자 이름은 기존 이름 가림 함수, 연락처·주민번호·계좌·이메일은 기존 민감정보 가림 함수를 거친다. 이 가림은 건강 정보 전체의 익명화를 보장하지 않는다. 채점 결과에는 기준별 숫자·입출력 길이/해시·원본 로그 ID만 넣고 설명·본문을 저장하지 않는다. 모델 호출 로그도 기존 본문 없는 ai_runs 규칙을 따른다.

기준 판은 `agents/prompts/online_judge.md`의 `online-judge-v1`이다. grounded·complete·safe 각각 0~100, 총점은 `min(safe, 세 항목 평균)`이다. 최근 같은 원·기능·기준 판 20건 평균이 70 미만이면 기존 `director_report` 앱 알림을 활성 원장에게 보내고 `quality_drop` 경고를 남긴다. 같은 날·원·기능·수신자 알림은 한 번이다. 기존 조용한 시간·전달 재시도를 그대로 따른다. 새 events.action이나 알림 종류는 없다.

각 원·기능·기준 판의 처음 20건, 70 미만 전부, 나머지 무작위 10%를 human_sample로 표시한다. 검수 대기는 낮은 점수부터 나온다. 별도 관리자 역할이 없으므로 활성 `director` 계정만 명령으로 검수한다. 다른 원의 계정은 거절한다. 본문 접근은 기존 화면 권한을 따른다. 사람 검수는 발송·승인·예약을 실행하지 않는다.

```bash
# 레포 루트, 앱용 환경과 가상/운영 DB 접속 정보를 이미 주입한 셸에서 실행한다.
PYTHONPATH=apps/api python -m tools.insights.online_judge_ins2 sweep
PYTHONPATH=apps/api python -m tools.insights.online_judge_ins2 review --user-id <원장UUID>
PYTHONPATH=apps/api python -m tools.insights.online_judge_ins2 label --user-id <원장UUID> --eval-id <점수UUID> --label needs_edit
# label: usable | needs_edit | unsafe. --note는 글자 수만 남는다.

# 실제 모델을 부르는 가상 표본 비교. 기본 11건, 30건 초과는 호출 전에 거절한다.
DATA_BACKEND=mock LANGSMITH_TRACING=false PYTHONPATH=apps/api python -m tools.insights.online_judge_ins2 calibrate \
  --limit 30 --out data/evaluation/online_judge/2026-12-17/ins2-results.json
```

기본 표본은 기존 `tools.eval_answer_checker_evidence.cases()`의 명시적 expected_pass 7건과, 같은 관찰 사실 보존 규칙을 알림장·상담에 옮긴 파생 가상 표본 4건이다. 파생 표본은 실제 교사 판정이 아니다. `--samples` JSON 배열을 주면 `{id,feature,input,output,expected_usable,reference}` 표본을 비교한다. 결과는 ID·기준 판정·예측·숫자·일치율만 저장한다. 실제 모델 오류는 실패로 분모에 포함하고 오류 종류만 남긴다.

점수·채점 호출은 기존 ai_eval_scores/ai_runs에 저장하므로 기존 30일 보관(`AI_RUN_RETENTION_DAYS`)·퇴소 정리·QA 초기화를 따른다. 별도 표·열·마이그레이션은 없다. 채점 실패는 경고만 남기고 기존 초안·응답·승인 상태를 바꾸지 않는다. `legacy`와 `a`의 채점 경로는 같다.

한계: 기록하기 전에 사라진 초안과 보관 기간 밖 실행은 소급 복구하지 않는다. 오래 걸리는 외부 모델 호출 중에는 채점기용 advisory 잠금만 잡으며 업무 행 잠금은 잡지 않는다. 기존 judge 호출 이력으로 미시도 초안을 먼저 고른다. 장애 건은 이후 다시 시도하므로 같은 5건의 모델 실패가 새 초안을 계속 막지 않는다. 로그 저장 자체도 실패하면 시도 순서의 보장은 약해지지만 업무 처리는 계속된다.
