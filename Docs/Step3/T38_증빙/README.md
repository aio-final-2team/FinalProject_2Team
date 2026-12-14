# T38 자기 성찰 결과서 증빙 — 기존 독립 시험 원본

> 2026-12-14 등록 · 강사님 피드백 FB-033-2 "제출본 링크와 시험 원출력이 열리는지 확인해 주세요"에 따라 [T38 결과서](../T38_자기성찰_로직_테스트_결과서.md) 부록 E의 등록 후보를 올렸다.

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
