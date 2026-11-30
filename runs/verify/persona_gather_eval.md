# Persona gather 평가 검증

## 구현 범위

- `--gather fixed|agent`를 추가했고 기본값은 `fixed`다. 실행 스크립트는 `PERSONA_GATHER` 환경변수와 명령행 인자를 받는다.
- agent 경로는 앱의 `RequestToolbox`와 `gather()`를 사용한다. 평가 기준일 `2026-11-26`, 요청 접수일, 보호자·아이·반·기관 범위를 맞췄고 문서 검색에 기준일을 전달한다.
- `forecast`, `law_article`은 도구 스펙에 보이지만 평가 어댑터에서 외부 호출 없이 빈 목록을 반환한다. 아이 자료는 기존 `RequestToolbox` 함수를 그대로 호출한다.
- gather가 `None`을 반환하면 고정 검색을 사용하고 `gather_fallback`을 남긴다. 도구 호출·라운드·모델 호출 수 및 agent 전용 선택 점수를 결과에 추가했다.

## expected_tools 기준

50개 문항에 필드를 추가했다. 자료 확인이 필요한 문항은 `target`과 `data/fixtures/kg-demo-01` 시드 문서 종류에 맞춰 `documents`의 허용 doc_type을 지정했다. 여러 자료를 반드시 찾아야 하는 복합 질문 G1·G2·G3은 자료 종류별 호출을 각각 요구한다. 문항의 답 근거가 여러 자료 종류에 걸치는 A4·B1·C3·D1·E2·F3·H5는 허용 집합을 넓히고 `tool_note`를 달았다. 감독 단계에서 끝나는 안내·원장·담임·상담 및 미지원 medication/pickup 문항은 `null`로 제외했다.

## fake 평가

두 실행 모두 임시 Docker PostgreSQL과 `PERSONA_EMBEDDING=0`을 사용했다. OpenAI·기상청·법령 API 호출은 없었다.

- fixed: 50문항, 경로 `evidence 19 / no_evidence 16 / conflict 1 / director 2 / teacher 7 / guidance 5`, 실제 모델 호출 0. 결과: `/private/tmp/persona-gather-fixed.json`.
- agent: 50문항, 경로 `evidence 19 / no_evidence 17 / director 2 / teacher 7 / guidance 5`, 도구 선택 26/26, 전체 문항 평균 도구 호출 0.60, gather 실행 문항 평균 1.15, fallback 0, 다른 아이 범위 위반 0, 실제 모델 호출 0. 결과: `/private/tmp/persona-gather-agent.json`.

## 검증

- 대상 단위 시험: 15 passed.
- 전체 단위 시험: 669 passed, 6 failed. 실패는 macOS 셸에서 GNU `sha256sum`, GNU `date -d`, Bash `mapfile`을 요구하는 기존 backup/deploy 시험이다.
- Ruff: 변경 Python 파일 통과. `bash -n tools/run_persona_eval.sh` 및 평가 JSON 파싱 통과.

## 사용자가 실행할 real 측정 명령

`PERSONA_EMBEDDING=0 bash tools/run_persona_eval.sh --model real --gather agent --out /private/tmp/persona-gather-agent-real.json`

fake 계측 기준 기본 예상은 문항별 supervisor 1회(50), 문서 작성 약 1회(27), 검사 약 1회(26), judge 1회(50), gather는 도구 평가 대상 26문항에서 최소 1회씩(26)이다. 약 179회이며, gather는 문항당 최대 3라운드라 최대 78회까지 늘 수 있고, 실제 재작성·모델 실패에 따라 총량은 달라진다. 실제 모델 호출은 수행하지 않았다.
