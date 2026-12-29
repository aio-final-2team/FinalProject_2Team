# 보내기 전 돌봄 입력 보존

보호자가 하원 확인 카드에 적은 오는 분·관계·시간은 새 글을 보낸 뒤에도 같은 아이·같은 종류의 미전송 카드에서 이어져요. 새 서버 값을 우선하고 빈칸만 채워요. 새 투약 칸이 하나라도 있으면 이전 약·양·시간 전체를 이어받지 않아요. 글자의 뜻을 정하는 규칙은 추가하지 않았어요.

기준은 develop `28463d0a2`예요. 모델은 사용하지 않았고 API 응답을 가상으로 고정했어요. 모든 아이·보호자 이름과 요청은 `[TEST]` 자료예요.

| 확인 | 판 × 폭 × 함수 | 결과 |
| --- | --- | --- |
| 하원 카드 재입력 방지 | 기준 판 × 390·1280 × 1 = 2 | 2개 모두 값이 비어서 실패 |
| 입력 보존·새 값 우선·아이와 종류 분리·보낸 값 분리·투약 격리 | 변경 판 × 390·1280 × 4 = 8 | 모두 통과 |

실행 원본은 `before.txt`, `after.txt`, 문항과 기대는 `cases.json`, 결과·사진 해시는 `results.json`이에요. 화면 여덟 개와 정정 안내 단위 여섯 개를 함께 실행해 `14 passed`를 확인했어요. 타입 검사와 웹 빌드도 통과했어요. 사진은 [전후 화면](../../../../../Docs/QA/assets/화면/2026-12-29_돌봄_입력_보존/)에 있어요.

다시 확인하려면 맥에서 기존 의존성과 테스트 환경을 사용해 `apps/web`에서 `node node_modules/typescript/bin/tsc -b --noEmit`, `node node_modules/vite/bin/vite.js build`를 실행한 뒤 저장소 루트에서 `DATA_BACKEND=mock JWT_SECRET=testtesttesttesttesttesttesttesttest python -m pytest tests/integration/api/test_buddy_draft_keep.py -q -o tmp_path_retention_policy=failed -o tmp_path_retention_count=1`를 실행해요. `DATABASE_URL`과 `TEST_DATABASE_URL`은 비워요. 브라우저는 화면을 띄우지 않고 실행하고, 브라우저 라이브러리가 없으면 건너뛰어요. 사진 저장이 필요하면 `SMALL_CAPTURE`에 저장 폴더와 `SMALL_PHASE`에 `before` 또는 `after`를 정해요.

판정 범위는 카드 상태와 전송 값이에요. 실제 판단 정확도·실사용 자료 정확도는 이 시험으로 평가하지 않아요.

저장한 실행 출력은 줄끝 공백만 제거했어요. 시험 결과와 문구는 그대로예요.
