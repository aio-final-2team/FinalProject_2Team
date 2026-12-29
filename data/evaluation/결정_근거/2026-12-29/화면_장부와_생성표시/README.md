# 오늘 음식·사진 활동·기억을 서버 값으로 표시해요

화면이 음식 이름과 기억 문구를 다시 해석하거나 사진 활동의 제목으로 선택을 복원하지 않도록 바꿨어요. 실제 아이·보호자 정보 없는 `[TEST]` 응답으로 확인했어요. AI 호출·지시문 변경은 없고, 모델 성능을 평가한 수치가 아니에요.

| 번호 | 문항과 합격선 | 앞 판 | 바뀐 판 |
| --- | --- | --- | --- |
| W-16 | 점심 7가지 전부를 순서대로 표시해요. 이름 안의 쉼표를 유지하고 알레르기 표시를 이름에 섞지 않아요. 고른 두 음식만 저장해요. pending·unread·미상·누락·미래 음식은 제외해요. | 두 폭 모두 `볶음밥⑤ 잘 먹음` 한 개만 표시했어요. 전체 표시에서 실패해 나머지 검증에는 이르지 못했어요. 0/2 | 두 폭 모두 전체 흐름을 통과했어요. 2/2 |
| W-30 | 직접 쓴 고정 문구·표시 없는 옛 행을 남기고, 자동 사유만 접어요. 자동 제목만 내용 미리보기로 바꿔요. | 선생님 새 화면은 직접 쓴 사유를 접었고, 옛 선생님·원장 화면은 자동 사유를 접지 못했어요. 0/6 | 세 화면 × 두 폭 모두 통과했어요. 6/6 |
| W-28 | 같은 제목 둘 중 둘째만 선택·수정한 뒤 다시 열어도 첫째는 그대로예요. 새로고침 시 고친 글과 번호를 보존해요. 재조회하면 새 후보에 옛 수정을 덮지 않고 이전 작성본은 새 확정 전까지 기기에 남겨요. 초안 요청에는 후보 번호·확인 안내를 넣지 않아요. | 두 폭 모두 첫째까지 선택·수정됐어요. 0/2 | 둘째만 유지하고 복원·재조회·전송까지 통과했어요. 2/2 |

화면 흐름은 W-16 1개 × 2폭, W-30 3개 × 2폭, W-28 1개 × 2폭으로 판마다 10개, 두 판을 합쳐 20개예요. 각 흐름을 판·폭마다 한 번씩 실행했어요. 화면 한 흐름 안의 여러 검증을 문항 수로 부풀리지 않아요. 전·후 사진은 [화면 폴더](../../../../../Docs/QA/assets/화면/2026-12-29_E3/)에 20장 있어요.

W-16·W-30 앞 판은 `86c903b7e`의 세 화면 파일을 비교 기준으로 썼어요. 나머지는 병합판 `5b8c13fc2`를 유지하고 같은 가상 응답을 줘서 화면 차이만 비교했어요. W-28 앞 판은 `5b8c13fc2` 그대로예요. 바뀐 판은 이 자료와 함께 들어간 코드예요. `sources.sha256`에 실행한 새 시험 파일의 해시를 남겼어요.

서버 번호 시험은 AI가 임의로 준 번호를 쓰지 않고, 같은 제목인 후보 둘에 고유 UUID를 붙이며, 다시 조회하면 새 UUID를 주는지 확인해요. 기억 저장 시험은 mock·DB·커밋 뒤 세 경로 × 사유 네 종류와 공통 제목 표시를 확인해요. 기존 사진·동의·기억·하루 마무리의 관련 시험도 함께 확인해요.

최종 통과 숫자는 `results.json`과 `after.log.gz`에서 확인할 수 있어요. 건너뛴 한 건은 모의 모드에 규칙을 제안하는 기억 AI가 없는 경우예요. 전체 DB·전체 단위 시험은 통합 확인에서 별도로 진행해요.

## 자료

- `cases.json`: 가상 입력과 정답이에요.
- `before-w16-w30.log.gz`: 앞 화면 8개의 원본 결과예요. 의도한 문제로 8개 모두 실패해요.
- `before-w28.log.gz`: 앞 화면 2개와 서버 번호 1개의 원본 결과예요. 의도한 문제로 3개 모두 실패해요.
- `after.log.gz`: 바뀐 판의 관련 시험 원본 결과예요.
- `results.json`: 판·반복 수·집계예요.
- 시험 코드는 `tests/integration/api/test_record_meals_screen.py`, `test_memory_flags_screen.py`, `test_note_candidates_screen.py`와 `tests/unit/test_memory_presentation.py`, `test_note_candidate_ids.py`예요. 문항·정답은 같은 파일에 있어요.

## 다시 확인해요

웹을 빌드하고 Chromium headless와 격리된 시험 DB가 준비된 환경에서 저장소 루트에서 실행해요. 외부 AI 공급자는 가짜 응답으로 바꿔요. `TEST_DATABASE_URL`은 시험 전용 DB여야 해요.

```bash
DATA_BACKEND=mock python -m pytest \
  tests/integration/api/test_record_meals_screen.py \
  tests/integration/api/test_memory_flags_screen.py \
  tests/integration/api/test_note_candidates_screen.py \
  tests/unit/test_note_candidate_ids.py tests/unit/test_memory_presentation.py \
  tests/unit/test_day_close_tools.py tests/integration/db/test_day_close_tools_db.py \
  tests/integration/api/test_note_activities.py tests/integration/api/test_memories.py \
  tests/integration/api/test_openapi.py -q --tb=short -rs \
  -o tmp_path_retention_policy=failed -o tmp_path_retention_count=1
```

서버의 권한·사진 동의 경로는 기존 관련 시험으로 확인해요. 실제 식단의 정확성, 실제 사진 AI의 판단 품질, 전체 서비스의 운영 성공률은 이 수치로 판단하지 않아요.

압축한 로그는 원본 바이트를 그대로 보관해요. `gzip -dc after.log.gz`로 읽을 수 있어요.
