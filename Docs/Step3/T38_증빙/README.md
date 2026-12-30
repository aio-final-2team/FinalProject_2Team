# T38 자기 성찰 결과서 증빙 — 기존 독립 시험 원본

> 2026-12-14 등록, 12/15 추가(아래 "12/15 추가" 두 절) · 강사님 피드백 FB-033-2 "제출본 링크와 시험 원출력이 열리는지 확인해 주세요"에 따라 [T38 결과서](../T38_자기성찰_로직_테스트_결과서.md) 부록 E의 등록 후보를 올렸다.

## 무엇인가

- **출처:** 12/02 로컬 독립 검증 작업 폴더 `Yuchion-T38-STEP06-7`의 `evidence/` 36개와 `tests/test_step67_db.py` 1개. 기준 버전은 `8559e04`다.
- **원본 확인:** 올린 37개 중 `artifact-hashes.json` 자신을 뺀 36개는 그 파일에 해시가 기록돼 있다. 12/14에 원본 sha256을 다시 계산해 보니 36개 모두 기록과 같았다.
- **바꾼 것:** 로컬 작업 폴더 경로(사용자 폴더 이름 포함) 297곳을 `<LOCAL_WORKDIR>`로 바꿨다(25개 파일). 그 밖의 내용은 그대로다. 그래서 이 파일들은 `artifact-hashes.json`의 해시와 다르다. 아래 표에 원본 해시와 올린 파일 해시를 같이 적었다.
- **줄바꿈:** 저장소는 줄바꿈을 LF로 저장한다(`.editorconfig`). 원본은 윈도 줄바꿈(CRLF)이라, 경로를 바꾸지 않은 파일도 올린 파일 해시가 원본 해시와 다르다. 원본의 CRLF를 LF로 바꾸면 저장소 파일과 바이트가 같다(12/14, 경로를 바꾸지 않은 12개 모두 확인). `tests/test_step67_db.py`는 원본 66줄 중 1줄만 CRLF였고, `care-db-50.xml`은 줄바꿈이 없는 한 줄이라 해시도 같다. 표의 '올린 파일 sha256'은 GitHub에서 받은 파일 기준이다.
- **점검:** 자격증명·API 키·환경변수 값은 없다. 키 패턴(`sk-`)에 걸린 10줄은 시험 이름 `test_non_inquiry_intent_is_always_ask[ask-…]`의 `ask-`였다. 아이 정보는 가상 시드(별빛반)뿐이다.
- **다시 실행하지 않았다.** 12/02 실행 결과를 그대로 옮긴 것이다. 결과서의 25/25·800/802·CARE PASS는 이 원본으로 확인할 수 있지만, 등록하면서 시험을 다시 돌린 것은 아니다.

## 파일

| 파일 | 내용 | 원본 sha256(앞 12자) | 경로 바꿈 | 올린 파일 sha256(앞 12자, 저장소 LF) |
| --- | --- | --- | ---: | --- |
| [`baseline.json`](baseline.json) | 기준 버전·환경 | `5fa5685dd9f4` | 1 | `3a699d55b48f` |
| [`lineage.json`](lineage.json) | 실행 계보 | `f5a09f07b715` | 1 | `d806eb7c6512` |
| [`venv-packages.json`](venv-packages.json) | 가상환경 패키지 목록 | `ea41a4dfb925` | - | `1d9607ac0b82` |
| [`node-plan.json`](node-plan.json) | 핵심 Mock 25개 시험 목록 | `6a12403797b4` | - | `8b3a2ef7b70e` |
| [`execution-index.json`](execution-index.json) | 채택 실행 목록(800/802) | `dd90d6e8a008` | 175 | `40e72b34103d` |
| [`cases/CARE-R02.json`](cases/CARE-R02.json) | CARE-R02 반복 제어(7.1) | `d0a9208816b9` | - | `20f605175248` |
| [`cases/CARE-DB-blocked.json`](cases/CARE-DB-blocked.json) | DB/API 발송 차단 R04 | `5f8d22495469` | - | `036ab2989e87` |
| [`cases/CARE-DB-with_edit.json`](cases/CARE-DB-with_edit.json) | DB/API R05·R13·R14·R15(7.2) | `62dd7155d11e` | - | `af5b1e7fac55` |
| [`cases/CARE-DB-resolve_only.json`](cases/CARE-DB-resolve_only.json) | DB/API R05·R13·R14·R16(7.2) | `adf337709bc1` | - | `410b063772d8` |
| [`independent.xml`](independent.xml) | 독립 시험 JUnit 결과 | `179aede75552` | - | `75ea1f1194ec` |
| [`care-db-50.xml`](care-db-50.xml) | CARE DB 시험 JUnit 결과 | `02a777fe45b4` | - | `02a777fe45b4` |
| [`fake-audit.json`](fake-audit.json) | 통제 Fake 집계 | `462345a7762c` | - | `470af99ee498` |
| [`findings.json`](findings.json) | 잔여 위험 | `02b43b42d57b` | - | `2bd65695a4c9` |
| [`tests/test_step67_db.py`](tests/test_step67_db.py) | CARE DB/API 시험 코드(7.2) | `ad18e3257506` | - | `a8f953d5cbdb` |
| [`aggregate.run.json`](aggregate.run.json) | 채택 실행 기록(명령·시각·결과) | `f871196399cf` | 6 | `308546b3ec92` |
| [`baseline-drift.run.json`](baseline-drift.run.json) | 채택 실행 기록(명령·시각·결과) | `ae6da5fd474f` | 5 | `bb71a45ba4bc` |
| [`cap-151.run.json`](cap-151.run.json) | 채택 실행 기록(명령·시각·결과) | `feebe6d3e12c` | 6 | `9a49475a47c6` |
| [`care-db-50.run.json`](care-db-50.run.json) | 채택 실행 기록(명령·시각·결과) | `dab8b30d3c92` | 5 | `88d54785d06c` |
| [`dbgraph-0-30.run.json`](dbgraph-0-30.run.json) | 채택 실행 기록(명령·시각·결과) | `0032fe07abd9` | 5 | `9f9577688750` |
| [`dbgraph-1-31.run.json`](dbgraph-1-31.run.json) | 채택 실행 기록(명령·시각·결과) | `b62b41c81e2c` | 5 | `9d81fa2ef72b` |
| [`dbhttp-0-40.run.json`](dbhttp-0-40.run.json) | 채택 실행 기록(명령·시각·결과) | `a367118aa771` | 5 | `8d85b0b0d663` |
| [`dbhttp-0-60.run.json`](dbhttp-0-60.run.json) | 채택 실행 기록(명령·시각·결과) | `5eed6f85ba28` | 5 | `86fbee5cb117` |
| [`dbhttp-1-41.run.json`](dbhttp-1-41.run.json) | 채택 실행 기록(명령·시각·결과) | `7750fbab3687` | 5 | `b6d74e66ff88` |
| [`dbhttp-1-61.run.json`](dbhttp-1-61.run.json) | 채택 실행 기록(명령·시각·결과) | `b9e19fddea69` | 5 | `cf364bda619a` |
| [`dbhttp-2-42.run.json`](dbhttp-2-42.run.json) | 채택 실행 기록(명령·시각·결과) | `ce2391a5c49d` | 5 | `107dc0cee3b5` |
| [`external.run.json`](external.run.json) | 채택 실행 기록(명령·시각·결과) | `779c27fb5f3a` | 5 | `1d74f61dd692` |
| [`fake.run.json`](fake.run.json) | 채택 실행 기록(명령·시각·결과) | `4ec9677878c8` | 6 | `356ff4e1c9d3` |
| [`independent.run.json`](independent.run.json) | 채택 실행 기록(명령·시각·결과) | `63d2233efb6b` | 5 | `704abaaf81a7` |
| [`nd09.run.json`](nd09.run.json) | 채택 실행 기록(명령·시각·결과) | `4e5bc494340b` | 5 | `1cf2cf6dda54` |
| [`offline-manifest-blocks-live.run.json`](offline-manifest-blocks-live.run.json) | 채택 실행 기록(명령·시각·결과) | `0f31fb3e74fb` | 6 | `86f2cef89179` |
| [`quality-v1-rerun.run.json`](quality-v1-rerun.run.json) | 채택 실행 기록(명령·시각·결과) | `791269a7e497` | 5 | `a7e179478627` |
| [`resume-complete.run.json`](resume-complete.run.json) | 채택 실행 기록(명령·시각·결과) | `85c86c94de12` | 7 | `a75ddc8de0a6` |
| [`resume-partial.run.json`](resume-partial.run.json) | 채택 실행 기록(명령·시각·결과) | `c60f6c00ce8f` | 7 | `155bd0982f93` |
| [`unapproved.run.json`](unapproved.run.json) | 채택 실행 기록(명령·시각·결과) | `a52b12b2e92e` | 6 | `449a91aff664` |
| [`unit.run.json`](unit.run.json) | 채택 실행 기록(명령·시각·결과) | `fd9544e85487` | 5 | `0f143e6291b2` |
| [`validate.run.json`](validate.run.json) | 채택 실행 기록(명령·시각·결과) | `dc0f08e6cf76` | 6 | `41c0404fe6b6` |
| [`artifact-hashes.json`](artifact-hashes.json) | 파일 해시(무결성 기록, 원본 그대로) | `e6f6470feaf5` | - | `af1c3b03e47c` |

## 12/15 추가 — 선정 시험 JUnit 10개

12/15 강사님 T38 피드백(결과서 v0.9 대상) 1번은 "실행 목록·JUnit 결과·대표 사례 원본에서 개인 PC 경로를 지운 뒤 검토자가 열 수 있게" 해 달라는 것이었다. 12/14에는 JUnit 중 `independent.xml`·`care-db-50.xml` 2개만 올렸다. 그래서 같은 작업 폴더의 `evidence/`에서 800/802의 나머지 JUnit 10개를 더 올렸다.

- **원본 확인:** 10개 모두 원본 sha256이 `artifact-hashes.json`의 기록과 같았다.
- **바꾼 것:** `external.xml`에서만 로컬 경로 2곳을 바꿨다. 작업 폴더 1곳은 `<LOCAL_WORKDIR>`로, pytest 임시 폴더 1곳은 `<LOCAL_TEMP>`로 바꿨다. XML 안이라 꺾쇠는 `&lt;LOCAL_WORKDIR&gt;`처럼 이스케이프해 넣었다(12/15 영민 리뷰: 처음에 그대로 넣어 XML이 열리지 않았다). 이 파일은 줄바꿈도 CRLF를 LF로 바꿨다. 나머지 9개는 줄바꿈이 없는 한 줄 파일이라 원본과 바이트가 같다.
- **점검:** 키 패턴(`sk-`)에 걸린 것은 `unit.xml` 시험 이름의 `ask-complaint` 같은 `ask-…`뿐이다. `hostname`은 12/14에 올린 `independent.xml`과 같은 시험 PC 이름이다.
- **다시 실행하지 않았다.**

| 파일 | 내용 | 원본 sha256(앞 12자) | 경로 바꿈 | 올린 파일 sha256(앞 12자, 저장소 LF) |
| --- | --- | --- | ---: | --- |
| [`unit.xml`](unit.xml) | 선정 단위 시험 JUnit(274) | `6d706e84c516` | - | `6d706e84c516` |
| [`external.xml`](external.xml) | 선정 외부 시험 JUnit(43, 실패 1건은 아래 재실행으로 대체) | `7a94f91663c1` | 2 | `06cc7f308373` |
| [`quality-v1-rerun.xml`](quality-v1-rerun.xml) | external 실패 1건의 v1 기준(`4854140`) 재실행 JUnit | `6d76a8e3c827` | - | `6d76a8e3c827` |
| [`dbgraph-0-30.xml`](dbgraph-0-30.xml) | 선정 DB Graph 시험 JUnit(38) | `6688f06813a9` | - | `6688f06813a9` |
| [`dbgraph-1-31.xml`](dbgraph-1-31.xml) | 선정 DB Graph 시험 JUnit(38) | `b688c14d141d` | - | `b688c14d141d` |
| [`dbhttp-0-60.xml`](dbhttp-0-60.xml) | 선정 DB HTTP 시험 JUnit(125) | `823c84a1f32b` | - | `823c84a1f32b` |
| [`dbhttp-1-61.xml`](dbhttp-1-61.xml) | 선정 DB HTTP 시험 JUnit(125) | `8890075c66ed` | - | `8890075c66ed` |
| [`dbhttp-2-42.xml`](dbhttp-2-42.xml) | 선정 DB HTTP 시험 JUnit(125) | `f57889ffe0cc` | - | `f57889ffe0cc` |
| [`nd09.xml`](nd09.xml) | 독립 시험 ND-09 Mock JUnit(1) | `ff3e5e51b825` | - | `ff3e5e51b825` |
| [`baseline-drift.xml`](baseline-drift.xml) | 독립 시험 기준 버전 변경 감지 JUnit(3) | `e0c7e16ff048` | - | `e0c7e16ff048` |

### 원본으로 다시 센 결과(12/15, 재실행 아님)

| 실행 | JUnit 시험 수 | 실패 | 채택 |
| --- | ---: | ---: | --- |
| unit | 274 | 0 | 274 PASS |
| external + quality-v1-rerun | 43 + 1 | 1 + 0 | 43 PASS(실패 1건은 v1 fixture 불러오기 불일치라 v1 기준 재실행 결과를 채택, `execution-index.json`의 `runs` 분류) |
| dbgraph-0-30·1-31 | 76 | 0 | 76 PASS |
| dbhttp-0-60·1-61·2-42 | 375 | 0 | 375 PASS(첫 시도 `dbhttp-0-40`·`1-41`은 수집 단계 폴더 경합으로 중단돼 JUnit 없음, 같은 node를 다시 돌린 결과) |
| **선정 합계** | | | **768 PASS** |
| independent·care-db-50·nd09·baseline-drift | 27 + 3 + 1 + 3 = 34 | 2 | 32 PASS / 2 FAIL(완료 문구 2건) |
| **전체** | | | **800/802** |

- `execution-index.json`의 node 802개를 세어도 같다. 선정 768개는 모두 PASS이고, 독립 34개는 PASS 32·FAIL 2다.
- **핵심 Mock 25개:** 12/02 집계 도구의 규칙으로 `execution-index.json`에서 다시 세면 25개 모두 PASS다. 규칙은 아래 node 이름을 고르는 것이다.
  - `test_step67_graph.py::test_care_content_flow`(CARE-R09 제외) + `::test_internal_shape` = 21
  - `test_step67_nd09.py` = 1
  - `test_t38_step66_graph.py::test_sc11_checker_nonobject_then_object` = 1
  - `test_t38_supplemental.py`의 `nonobject_json` = 2

## 12/15 추가 — V2 경계 사례 원본 5개

결과서 6.3의 V2-05~08은 [`findings.json`](findings.json)이 가리키는 사례 파일에 12/02 관측이 있다. 이 파일들은 12/14에 올리지 않았다. 결과서 8.2에서 12/21 재검증과 나란히 비교할 수 있게 같은 폴더의 `evidence/cases/`에서 더 올렸다. 5개 모두 원본 sha256이 `artifact-hashes.json`의 기록과 같다. 로컬 경로·자격증명은 없고, 줄바꿈만 CRLF를 LF로 바꿨다. `STRUCT-W06-1`과 `-2`는 동시 처리 1개·2개 조건의 결과이며 원본 내용이 같다.

| 파일 | 내용 | 원본 sha256(앞 12자) | 경로 바꿈 | 올린 파일 sha256(앞 12자, 저장소 LF) |
| --- | --- | --- | ---: | --- |
| [`cases/COMPLETION-pickup.json`](cases/COMPLETION-pickup.json) | V2-05 귀가 완료 문구(기대·관측) | `1629971be575` | - | `74a4a0160f13` |
| [`cases/COMPLETION-medication.json`](cases/COMPLETION-medication.json) | V2-06 투약 완료 문구(기대·관측) | `9f82406ac531` | - | `3b8f1b80b849` |
| [`cases/CARE-R09.json`](cases/CARE-R09.json) | V2-07 검사 AI false 주입 | `8a6af07a4f53` | - | `d93ecd892cde` |
| [`cases/STRUCT-W06-1.json`](cases/STRUCT-W06-1.json) | V2-08 예상 밖 예외(동시 처리 1) | `65b1bf6f5578` | - | `66b1611c4c35` |
| [`cases/STRUCT-W06-2.json`](cases/STRUCT-W06-2.json) | V2-08 예상 밖 예외(동시 처리 2) | `65b1bf6f5578` | - | `66b1611c4c35` |

## 12/22 추가 — 실제 LLM 통제 평가 20건 요약

결과서 8.3의 근거다. 12/21 영민 실행(`d4d2605a`, `gpt-6-luna`, 1회차)의 조건별 요약 두 개를 [`llm20-1221/`](llm20-1221/README.md)에 올렸다. 사례별 원본은 지워져 없고, 요약은 실행 직후 출력을 담당자가 옮긴 것이다.

12/30 재실행(`58ef619`, 같은 20건)은 실행 기록·사례별 JSON·호출 목록까지 [`llm20-1230/`](llm20-1230/README.md)에 있다. 같은 날 V2-05~08 재시험과 X-01 발송 차단 연결 기록은 [`rerun-1230/`](rerun-1230/README.md)에 있다(결과서 8.2).
