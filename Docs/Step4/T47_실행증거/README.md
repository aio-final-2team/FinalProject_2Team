# T47 실행 증거

- 실행 날짜: 2026-12-14
- 코드 관문 기준 커밋: `68cc1b65` (`youngmin-t47-deck`)
- LLM: `gpt-6-luna` (DOCUMENT/CHECKER)
- 실제 OpenAI 호출: **12회 / 승인 상한 25회** (MA-02 6회, MA-06 명령 6회; 두 번째 명령은 자료 찾기 도구를 호출하지 못해 MA-06 증거로는 불인정)
- 실제 사용 토큰: 입력 31,312 · 출력 1,695 · 합계 **33,007**
- 데이터: **가상 데이터만 사용** (`ND-10`)
- LangSmith 프로젝트: `yuchion-t47-ma-evidence-20261214`; `.env`에서 `LANGSMITH_API_KEY`를 읽지 못해 run 조회가 401로 실패. trace 링크는 만들지 않음. 상세: `langsmith_runs.json`.

| MA | 시나리오 | 증거 파일 | LangSmith run ID | 결과(기대와 같음/다름) | 비고 |
| --- | --- | --- | --- | --- | --- |
| MA-01 | 문의 검색·기억 병렬 후 작성·검사·승인 대기 | `MA-01_run.log`, `MA-01_run.json` | 없음 | 실행 안 함 | 도구는 고정 20문항 전체 실행만 제공; 단일 문항·dry-run·호출 상한이 없어 승인 조건 불충족. 실제 호출 0회. MA-07에도 같은 제한. |
| MA-02 | ND-10 검사 후 재작성 | `MA-02_run.json`, `MA-02_run.log` | 없음 | **다름** | 6회, 16,636토큰. 재작성 2회 뒤 `handoff`; 기대한 오류 수정/완료 확인을 하지 못함. |
| MA-03 | 투약 확인 코드 관문 | `MA-03_pytest.log` | 없음 | 시험 기대와 같음 | `test_medication_request_line_always_gets_teacher_check` 1/1 통과. 실제 모델 trace 없음. |
| MA-04 | 답변 승인 후 발송 | `MA-04_pytest.log` | 없음 | 부분 통과 | PostgreSQL 파라미터 통과. mock 파라미터는 `DATA_BACKEND=db` 설정에서 `user_consents` 테이블 오류; 스크립트 실패로 mock API suite는 건너뜀. |
| MA-05 | 진행 AI 도구 선택 후 확인 지점 정지 | `MA-05_run.json`, `MA-05_run.log` | 없음 | 실행 안 함 | dry-run은 5장면, 예상 4회 호출. 장면 선택 옵션이 없어 단일 장면 외 실행은 하지 않음. 실제 호출 0회. |
| MA-06 | 자료 찾기 도구 선택·호출·종료 | `MA-06_run.json`, `MA-06_run.log` | 없음 | **다름 / 흐름 미실행** | 6회, 16,371토큰 사용. `--cases` 경로에서 `toolbox_for` 미전달을 확인해 자료 찾기 노드 실행으로 볼 수 없음. 이 호출은 상한 총계에 포함. |
| MA-07 | 병렬 검색·기억 합류 | `MA-01_run.log`, `MA-01_run.json` | 없음 | 실행 안 함 | MA-01과 같은 무상한·단일 선택 제약. 실제 호출 0회. |
| MA-08 | 실패 시 폴백·사람 이관 | `MA-08_pytest.log` | 없음 | 시험 기대와 같음 | `test_gather_failure_uses_legacy_fixed_input`, `test_checker_fails_twice_gives_check_failed_and_keeps_draft` 2/2 통과. 실제 모델 trace 없음. |
| MA-09 | 정상 요청의 잘못된 범위 거절 방지 | `MA-09_pytest.log` | 없음 | 시험 기대와 같음 | `test_normal_or_safety_questions_are_not_scope_rejections` 5/5 통과. 실제 모델 trace 없음. |

## 호출 상한 및 미실행 항목

MA-02 dry-run 추정 2회(실제 6회), MA-06 dry-run 추정 2회(실제 6회), 총 실제 호출 12회로 25회 이하다. 각각 `--max-api-calls 6` 및 `8`을 설정했다. MA-01/07 전체 20문항과 MA-05 다중 장면 실행은 상한을 넘기거나 요청한 단일 시나리오를 지킬 수 없어 하지 않았다.

MA-02 ND-10은 예전 trace에 재작성 이력이 있는 문항이다. 이번 실제 응답은 빈 작성 줄과 `memo_left_out` 검사를 반복해 handoff로 끝났다. MA-06 명령은 실행됐지만 현재 선택 문항 harness가 `toolbox_for`를 제공하지 않아 자료 찾기 에이전트는 호출하지 않았다. 도구 코드를 수정하거나 다른 API 경로를 임의로 만들어 실행하지 않았다.

코드 관문: MA-03 1/1, MA-08 2/2, MA-09 5/5 통과; MA-04의 PostgreSQL 파라미터는 통과했으나 mock 파라미터 실패로 스크립트 전체는 실패. 전체 시험 보고는 각 로그 파일을 참조한다.
