# 기억 압축과 사용 기록

압축 규칙은 `app/modules/memories/prompt_policy.py` 한 곳에 있다. 저장 원문은 바꾸지 않는다. A의 일반 문의·민원(`risk_level=normal`)에서 30일이 지난 이전 턴만 접는다. 최신 두 턴과 최신 말투 한 건을 남기고, 오래된 말투와 일반 대화는 원문 앞부분을 순서대로 발췌한 한 줄로 만든다. 각 발췌는 60자, 합친 내용은 240자다. 같은 발췌는 한 번만 넣고, 접은 말투가 더 길어지면 원래 입력을 유지한다. 이는 모델이 쓴 의미 요약이 아니며, 생략 표시를 붙인 입력 예산 규칙이다. 모델을 추가 호출하지 않으므로 `memory_compact` AI 호출도 발생하지 않는다.

선호·규칙·돌봄 기억은 압축 대상에서 뺀다. 최신 교체 기억은 기존 `CURRENT_MEMORY` 필터를 따른다. M1에서 정한 읽기 상한은 그대로다. 보존은 저장본을 압축 때문에 삭제하지 않는다는 뜻이며, M1 상한 밖의 기억까지 모두 프롬프트에 넣는다는 뜻은 아니다. 관련 기억을 먼저 선택하는 M3는 별도 묶음이다.

위험 판단과 인용 위치는 여전히 원문 전체에 적용한다. 분할된 근거 구간이나 민감값 가림으로 원문과 길이가 달라진 입력은 압축을 생략한다. legacy에서는 기존 대화·말투 입력을 유지한다.

`ai_runs.memory_ids`·`rule_ids`에는 읽기 함수가 고른 원본 ID가 들어간다. 말투 7건을 한 줄로 접으면 원본 7건의 ID를 모두 남긴다. 알림장 모델 호출은 아이별 맥락을 열어 반 공통 말투와 그 아이의 돌봄 기억만 연결한다. target은 `daily_note_input`·입력 ID이고 child_id로 아이별 초안을 구분한다. 답변의 target은 `request`·요청 ID다. 작성자와 검사자의 role을 따로 기록한다.

승인 답 검색은 동일한 유효 자료 조건·기존 유사도 문턱을 유지한다. 문턱 미달을 재기 위해 가장 가까운 유효 답 한 건의 점수를 읽고 문턱은 반환 전에 적용한다. 새 반환 필드는 없다. `saved_answer_selected`의 입력 판·초안 해시와 실제 모델 입력 여부를 `saved_answer_approved`의 카드 ID·카드 판·`edit_metrics`와 연결한다. 검색 실패·문턱 미달·대상 없음·비활성·벡터 형식 오류를 구분하며 원문은 복사하지 않는다.

수량과 길이 집계는 기존 L3 INFO 정책을 따른다(`LOG_DETAIL=debug`에서 출력). basic에서도 AI 호출의 기억·규칙 ID와 삭제·검색·승인 사건은 저장한다. 삭제 사건은 kind·사유 코드·경과 일수·시각뿐이다. 원본을 되살리는 복사본이나 새 표·열을 만들지 않는다.

## 재현

실행 직전 상위 시험 우선권 파일과 `WAIT_T1`을 확인하고, `mac-tower vps room`에서 1개 이상인지 확인한다. 모든 pytest는 한 번에 하나씩 실행한다.

```bash
# TEST_DATABASE_URL에 일회용 시험 PostgreSQL 주소를 넣은 상태에서 실행해요.
MT_MEM_COMPACT_OUTPUT="$PWD/data/evaluation/memory_scale/2026-12-17/compaction.json" \
  python -m pytest \
  tests/integration/db/test_mt_mem_compaction.py \
  tests/integration/db/test_mt_mem_records.py \
  tests/integration/db/test_mt_mem_reuse.py \
  tests/integration/db/test_mt_mem_actions.py \
  tests/unit/test_mt_mem_compact.py tests/unit/test_a_ownership.py \
  -q -p no:cacheprovider --tb=short
```

`compaction.json`은 작성기의 `question` 문자열을 잰다. 시스템·자료·기억을 합친 전체 프롬프트 길이는 아니다. 합성 일반 대화의 원문 길이·M1 입력 길이·압축 뒤 실제 작성 입력 길이와 원문·중요 돌봄 보존 여부만 기록한다. 시간·토큰·답변 품질의 개선을 주장하지 않는다. 원문·기억 본문은 측정 파일에 넣지 않는다.
