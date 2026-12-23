# 수정량과 운영 증빙 집계

저장소 루트에서 서비스 가상 환경의 Python을 쓴다. 집계는 기존 기록을 읽으며 업무 본문을 출력하거나 별도 표를 만들지 않는다.

```sh
PYTHONPATH=apps/api DATA_BACKEND=db python -m tools.insights.edit_insights 원장UUID --since 2026-12-07
PYTHONPATH=apps/api python -m tools.insights.team_ledger --github export.json --as-of 2026-12-13
python -m tools.insights.note_timer manual
```

`edit_insights`는 활성 원장 계정만 받는다. HTTP도 같은 함수를 `GET /api/v1/staff/insights/edits`로 부른다. `since`는 한국 시각 시작일(포함), 생략하면 보관 중인 전체 기록이다. `--classroom-id`는 수정량에만 적용한다. 다른 원의 반은 기존 scope 검사로 거절한다.

응답 `items`는 한국 시각 월요일 시작 주, 기능(`daily_note`, `reply`, `consultation_note`), 반, 처리 교사별이다. 공통 `events.detail.feature`와 `detail.edit` 숫자를 읽고 발송 또는 상담 확정 이력만 분모로 삼는다. `count`는 유효한 최종 이력 수, `unchanged_rate`는 원본과 같은 비율(0~1), `avg_edit_distance`는 평균 글자 편집 거리, `avg_edit_ratio`는 평균 수정 비율이다. 두 중앙값은 초 단위이며 시간 미기록은 제외하고 전부 미기록이면 null이다. 반은 알림장 입력·요청에 연결된 반을 우선하고, 없으면 당시 교사의 유일한 유효 반을 쓴다. 여러 반이면 null이다. 이벤트가 없는 기간을 성공으로 채우지 않는다.

`org_reactions`는 같은 기간 **원 전체**의 기능별 `views`, `followups`, `reinquiries`다. 반별·교사별 반응이나 만족도로 해석하지 않는다. 보호자 열람이 있어도 최종 편집 이력이 없는 기능을 포함한다. 운영 출력의 `org_preferences`는 `ai_eval_scores`에서 `feature=reply`, `target_type=approved_reply`인 승인본별 최신 명시적 불리언 `preference_applicable`, `preference_applied`를 센다. 판정이 없으면 분모에 넣지 않는다. 기억을 조회했다는 사실만으로 반영됐다고 판단하지 않는다.

`team_ledger`는 로컬 Git의 WBS 이력과 저장소 평가 자료를 읽는다. GitHub에는 접속하지 않는다. 입력을 생략하면 PR·검토·배포·수용 증빙은 미확인(null 또는 빈 목록)이다. `--as-of`는 해당 날짜까지의 WBS와 병합 PR, 보류 기간에 적용한다. 평가·배포·회귀 자료는 운영자가 비교할 판만 골라 내보내야 한다. 출력 키는 결정 장부 줄 번호다.

| 줄 | 자료와 집계 |
|---|---|
| 89 | mentor7와 `stages`: 실행 단계별 참여 역할 수·통과 수·분모. 역할 증빙 누락 수 별도 |
| 90 | `prs`, `issues`: 병합 PR 번호·T 번호·연결 이슈, 계획과 연결 안 된 PR 수 |
| 92·235 | `regression`: 실행된 필수 시험의 실패 수와 동일 SHA·suite·문항·실행 집합의 기능 켬→끔 비교 |
| 93 | `timeline`, WBS 검토자 이력: 첫 요청→첫 검토 초, 철회 뒤 새 검토자 또는 WBS 검토자 변경 |
| 94·270 | Git QA 표: 기능별 PASS·FAIL·재확인·미확인 수, 명시적인 시연 채택과 빌드 설정 |
| 95·96·253 | Git WBS 이력, `holds`: 선택 작업 착수 때 필수 작업 지연, 명시적 보류/재개 기간, 계획일↔실제 완료일 차이 |
| 110 | 위험 평가 JSON: 프롬프트 판별 긴급 문항 분모·모델/보정 후 누락 수와 비율 |
| 149 | 가상 사진 manifest와 등록 파일: 출처 확인·미확인·누락, 학습용·파생·제외 사유별 수 |
| 234 | `jobs`: 환경·실행 ID·배포 단계 소요 초·실패 단계. 단계 시작 전 실패는 소요 미확인 |
| 252 | WBS 전체 T 수와 병합 T 집합, `accepted`와 교집합인 검증 완료 수 |
| 254 | T05 ZIP의 실행 JSON·요약 CSV: BFCL/팀 문항판·strict별 통과 수와 각 분모 |
| 255·257 | 구조 비교 scores/raw·문항 검토표: 한 번에 제공한 도구 수별 완수율·시간·토큰, 고유 제외 문항·단계 소진 수 |
| 266 | T38/알림장 실행 JSON: 재작성별 보정·인계·실제로 시도한 발송 차단 수 |
| 267 | T47/T55 증빙: 실행 종류·통과 수·파일/trace/캡처 유무. 자료만 있고 실행 종류가 없으면 미확인 |

GitHub 입력 객체는 선택 필드로 `prs`, `issues`, `timeline`, `accepted`, `holds`, `jobs`, `stages`, `build_flag`, `regression`, `evidence_modes`를 받는다. PR은 `number`, `mergedAt`, `title`, `body`의 WBS 작업 절, `closingIssuesReferences`(number/title)를 쓴다. 타임라인은 PR 번호를 키로 `review_requested`·`review_request_removed`의 `created_at`와 검토자 임시 코드, `reviewed`의 `submitted_at`을 담는다. 배포 job은 `name`, `run_id`, `steps`(name/number/conclusion/started_at/completed_at)를 쓴다. `accepted`는 수용을 확인한 T 번호 배열이다.

```json
{
  "prs": [{"number": 10, "mergedAt": "2026-12-12T00:00:00Z", "title": "T50", "closingIssuesReferences": []}],
  "accepted": ["T50"],
  "stages": [{"stage": "CI", "roles": ["photo", "note"], "passed": true}],
  "holds": [{"task": "T50", "date": "2026-12-01", "held": true}],
  "evidence_modes": {"SEC-01": "mock"},
  "build_flag": false,
  "regression": [
    {"id": 101, "sha": "abc", "suite": "required-v1", "flag": true, "cases": {"T50": {"Q01": "failed", "Q02": null}}},
    {"id": 102, "sha": "abc", "suite": "required-v1", "flag": false, "cases": {"T50": {"Q01": "passed", "Q02": null}}}
  ]
}
```

`evidence_modes`는 증빙 ID별로 운영자가 원자료에서 확인한 `live` 또는 `mock` 코드다. 모델 종류가 구조화된 JSON이면 그 값을 우선하고, 명시적 종류가 없을 때만 이 입력을 쓴다. 증빙 파일이 없거나 코드가 다르면 미확인이다. 로그나 캡처가 존재한다는 사실만으로 대역·실제를 추정하지 않는다.

PR 목록은 해당 마감일까지 병합된 전체 페이지를 내보낸다. `suite`는 비교할 기능 설정 하나를 제외한 환경·시험 판의 동일성을 운영자가 확인한 식별자다. 시험은 시간순으로 넣고 미실행은 null로 둔다. 출력에는 PR·문항 ID와 수치만 남기며 본문·검토 글·프롬프트는 복사하지 않는다.

`note_timer`는 같은 교사·같은 가상 자료로 직접 작성과 AI 검토를 둘 다 잰다. 각 방식에서 자료 읽기 직전 Enter로 시작하고 반 전체의 발송 준비가 끝나면 Enter로 멈춘다. 다음 짝에서는 먼저 하는 방식을 바꾼다. 출력은 두 경과 초와 차이뿐이다. 실제 교사 측정과 기기 설치·복구·설문·도입 실적은 담당자가 직접 확인해야 한다.
