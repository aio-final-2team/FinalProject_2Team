# T38 자기 성찰 결과서 증빙 — 기존 독립 시험 원본

> 2026-12-14 등록 · 강사님 피드백 FB-033-2 "제출본 링크와 시험 원출력이 열리는지 확인해 주세요"에 따라 [T38 결과서](../T38_자기성찰_로직_테스트_결과서.md) 부록 E의 등록 후보를 올렸다.

## 무엇인가

- **출처:** 12/02 로컬 독립 검증 작업 폴더 `Yuchion-T38-STEP06-7`의 `evidence/` 36개와 `tests/test_step67_db.py` 1개. 기준 버전은 `8559e04`다.
- **원본 확인:** 올린 37개 중 `artifact-hashes.json` 자신을 뺀 36개는 그 파일에 해시가 기록돼 있다. 12/14에 원본 sha256을 다시 계산해 보니 36개 모두 기록과 같았다.
- **바꾼 것:** 로컬 작업 폴더 경로(사용자 폴더 이름 포함) 297곳을 `<LOCAL_WORKDIR>`로 바꿨다(25개 파일). 그 밖의 내용은 그대로다. 그래서 이 파일들은 `artifact-hashes.json`의 해시와 다르다. 아래 표에 원본 해시와 올린 파일 해시를 같이 적었다.
- **점검:** 자격증명·API 키·환경변수 값은 없다. 키 패턴(`sk-`)에 걸린 10줄은 시험 이름 `test_non_inquiry_intent_is_always_ask[ask-…]`의 `ask-`였다. 아이 정보는 가상 시드(별빛반)뿐이다.
- **다시 실행하지 않았다.** 12/02 실행 결과를 그대로 옮긴 것이다. 결과서의 25/25·800/802·CARE PASS는 이 원본으로 확인할 수 있지만, 등록하면서 시험을 다시 돌린 것은 아니다.

## 파일

| 파일 | 내용 | 원본 sha256(앞 12자) | 경로 바꿈 | 올린 파일 sha256(앞 12자) |
| --- | --- | --- | ---: | --- |
| [`baseline.json`](baseline.json) | 기준 버전·환경 | `5fa5685dd9f4` | 1 | `38e2898d3499` |
| [`lineage.json`](lineage.json) | 실행 계보 | `f5a09f07b715` | 1 | `ab250e3a1ac9` |
| [`venv-packages.json`](venv-packages.json) | 가상환경 패키지 목록 | `ea41a4dfb925` | - | 원본과 같음 |
| [`node-plan.json`](node-plan.json) | 핵심 Mock 25개 시험 목록 | `6a12403797b4` | - | 원본과 같음 |
| [`execution-index.json`](execution-index.json) | 채택 실행 목록(800/802) | `dd90d6e8a008` | 175 | `c42c662a0998` |
| [`cases/CARE-R02.json`](cases/CARE-R02.json) | CARE-R02 반복 제어(7.1) | `d0a9208816b9` | - | 원본과 같음 |
| [`cases/CARE-DB-blocked.json`](cases/CARE-DB-blocked.json) | DB/API 발송 차단 R04 | `5f8d22495469` | - | 원본과 같음 |
| [`cases/CARE-DB-with_edit.json`](cases/CARE-DB-with_edit.json) | DB/API R05·R13·R14·R15(7.2) | `62dd7155d11e` | - | 원본과 같음 |
| [`cases/CARE-DB-resolve_only.json`](cases/CARE-DB-resolve_only.json) | DB/API R05·R13·R14·R16(7.2) | `adf337709bc1` | - | 원본과 같음 |
| [`independent.xml`](independent.xml) | 독립 시험 JUnit 결과 | `179aede75552` | - | 원본과 같음 |
| [`care-db-50.xml`](care-db-50.xml) | CARE DB 시험 JUnit 결과 | `02a777fe45b4` | - | 원본과 같음 |
| [`fake-audit.json`](fake-audit.json) | 통제 Fake 집계 | `462345a7762c` | - | 원본과 같음 |
| [`findings.json`](findings.json) | 잔여 위험 | `02b43b42d57b` | - | 원본과 같음 |
| [`tests/test_step67_db.py`](tests/test_step67_db.py) | CARE DB/API 시험 코드(7.2) | `ad18e3257506` | - | 원본과 같음 |
| [`aggregate.run.json`](aggregate.run.json) | 채택 실행 기록(명령·시각·결과) | `f871196399cf` | 6 | `d15e5ea5b039` |
| [`baseline-drift.run.json`](baseline-drift.run.json) | 채택 실행 기록(명령·시각·결과) | `ae6da5fd474f` | 5 | `6983d56f1929` |
| [`cap-151.run.json`](cap-151.run.json) | 채택 실행 기록(명령·시각·결과) | `feebe6d3e12c` | 6 | `e7bab157e613` |
| [`care-db-50.run.json`](care-db-50.run.json) | 채택 실행 기록(명령·시각·결과) | `dab8b30d3c92` | 5 | `5342f38a838c` |
| [`dbgraph-0-30.run.json`](dbgraph-0-30.run.json) | 채택 실행 기록(명령·시각·결과) | `0032fe07abd9` | 5 | `f26f1b42c621` |
| [`dbgraph-1-31.run.json`](dbgraph-1-31.run.json) | 채택 실행 기록(명령·시각·결과) | `b62b41c81e2c` | 5 | `0064e5728ba1` |
| [`dbhttp-0-40.run.json`](dbhttp-0-40.run.json) | 채택 실행 기록(명령·시각·결과) | `a367118aa771` | 5 | `c0d07950b5a1` |
| [`dbhttp-0-60.run.json`](dbhttp-0-60.run.json) | 채택 실행 기록(명령·시각·결과) | `5eed6f85ba28` | 5 | `26cc8117b809` |
| [`dbhttp-1-41.run.json`](dbhttp-1-41.run.json) | 채택 실행 기록(명령·시각·결과) | `7750fbab3687` | 5 | `5c2eff6417a2` |
| [`dbhttp-1-61.run.json`](dbhttp-1-61.run.json) | 채택 실행 기록(명령·시각·결과) | `b9e19fddea69` | 5 | `6543cce3017f` |
| [`dbhttp-2-42.run.json`](dbhttp-2-42.run.json) | 채택 실행 기록(명령·시각·결과) | `ce2391a5c49d` | 5 | `21d9d33e9e49` |
| [`external.run.json`](external.run.json) | 채택 실행 기록(명령·시각·결과) | `779c27fb5f3a` | 5 | `1fa417e7afb8` |
| [`fake.run.json`](fake.run.json) | 채택 실행 기록(명령·시각·결과) | `4ec9677878c8` | 6 | `cc30a864d839` |
| [`independent.run.json`](independent.run.json) | 채택 실행 기록(명령·시각·결과) | `63d2233efb6b` | 5 | `9d0638baa4f4` |
| [`nd09.run.json`](nd09.run.json) | 채택 실행 기록(명령·시각·결과) | `4e5bc494340b` | 5 | `6c767f02cdd8` |
| [`offline-manifest-blocks-live.run.json`](offline-manifest-blocks-live.run.json) | 채택 실행 기록(명령·시각·결과) | `0f31fb3e74fb` | 6 | `59d186e83232` |
| [`quality-v1-rerun.run.json`](quality-v1-rerun.run.json) | 채택 실행 기록(명령·시각·결과) | `791269a7e497` | 5 | `8fdf734c7142` |
| [`resume-complete.run.json`](resume-complete.run.json) | 채택 실행 기록(명령·시각·결과) | `85c86c94de12` | 7 | `154de716bcd3` |
| [`resume-partial.run.json`](resume-partial.run.json) | 채택 실행 기록(명령·시각·결과) | `c60f6c00ce8f` | 7 | `ca0d41f7524e` |
| [`unapproved.run.json`](unapproved.run.json) | 채택 실행 기록(명령·시각·결과) | `a52b12b2e92e` | 6 | `7e699dc8e979` |
| [`unit.run.json`](unit.run.json) | 채택 실행 기록(명령·시각·결과) | `fd9544e85487` | 5 | `46ded79d7ee3` |
| [`validate.run.json`](validate.run.json) | 채택 실행 기록(명령·시각·결과) | `dc0f08e6cf76` | 6 | `a6f4d1d998a8` |
| [`artifact-hashes.json`](artifact-hashes.json) | 파일 해시(무결성 기록, 원본 그대로) | `e6f6470feaf5` | - | 원본과 같음 |
