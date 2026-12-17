# 통합 QA 에이전트 구조 기준과 적용·복귀 안내

**통합 QA에서는 보호자 요청을 처리하는 AI 담당을 데이터별로 나누는 A안을 써요. 총 완수 건수는 비교 설계인 B안과 같고, 현재 코드 변경이 적다는 팀 결정에 따라 A안을 유지해요.**

```mermaid
flowchart TD
    rev["팀 서버 배포 버전이<br/>QA 기준과 맞는지 확인해요"] -->|일치| cfg[".env.server에 A 설정 명시<br/>AGENT_DESIGN=a"]
    rev -->|불일치| align["기준에 맞춰 배포한 뒤<br/>버전을 다시 확인해요"]
    align -->|다시 대조| rev
    cfg -->|배포 명령 실행| fresh["새 보호자 요청을 만들고<br/>A 배정 기록을 확인해요"]
    fresh -->|A 처리 확인| qa["통합 QA를 진행해요<br/>기존 요청은 시작 방식 유지"]
    qa -->|팀이 복귀를 결정하면| back[".env.server의 같은 줄 수정<br/>AGENT_DESIGN=legacy"]
    back -->|배포 명령 실행| check["새 요청의 배정 기록으로<br/>이전 방식 적용을 확인해요"]
```

| 이름 | 뜻과 쓰는 곳 | 근거 |
|---|---|---|
| A안 · 데이터별 분담 | 사진·알림장·일정·답변 담당이 각자 자료를 맡아요. 요청을 나누는 감독 AI가 다른 담당의 일을 이어 줘요. 통합 QA 적용값은 `a`예요. | [설계 비교 93–97행](../Step3/에이전트_구조_비교/결과_보고.md#L93) · `apps/api/app/core/config.py:48-51` |
| B안 · 역할별 분담 | 사진·알림장·상담 담당으로 나누고, 상담 담당이 문의와 시간 후보를 한 상담 건 안에서 함께 처리해요. 별도로 구현한 비교 설계이며 서비스 설정값에는 `b`가 없어요. | [설계 비교 93–97행](../Step3/에이전트_구조_비교/결과_보고.md#L93) · `apps/api/app/core/config.py:48-51` |
| 이전 방식 · `legacy` | 보호자 요청을 기존 요청 실행기와 요청 에이전트로 보내는 복귀 대상이에요. 위 비교 설계 B안과 구분해요. | `apps/api/app/modules/requests/requests.py:26-42` · `apps/api/app/modules/requests/runner.py:69-73` |

| 비교한 대상과 범위 | 저장된 결과 | 통합 QA 기준을 읽을 때의 전제 |
|---|---|---|
| 별도로 구현한 A안·B안 | 같은 평가 상황 150개를 안마다 2번씩 실행해 **각 233/300 완수**예요. 자동 채점 뒤 탈락 건을 익명 검수로 확인한 확정값이에요. | 2026-12-15에 코드 변경이 적은 A를 먼저 골랐고, 2026-12-16에 동점을 확인해 그 선택을 유지했어요. [의사결정 기록 · 구조-11](../결정_근거.md#L98) · [설계 비교 3–21행](../Step3/에이전트_구조_비교/결과_보고.md#L3) |
| 실제 서비스의 A·이전 방식 | 같은 150개 상황을 경로마다 2번씩 실행한 **자동 완수 A 51/300·이전 방식 30/300**이에요. 차이는 **7.00%p**로 사전 우세 기준 **8%p**에 못 미쳤어요. | 사람 재검수는 없었어요. 양쪽 모두 접수하지 못한 입력 30상황이 있어요. 별도 구현 비교와 접수 범위·채점 조건이 달라 완수율을 곧바로 비교할 수 없어요. 세부 원본은 아래 근거 절에 있어요. |

실제 서비스에서 A의 우세가 확정됐다는 뜻은 아니에요. **통합 QA를 A 기준으로 맞추되 `legacy`로 복귀할 수 있게 한다**는 2026-12-16 팀 결정이에요.

## 근거

- **코드 대조 범위** · 아래는 `ad2958df` 코드와 저장된 결과를 대조한 안내이며, 현재 서버에서 통합 QA를 실행한 결과는 아니에요. [설정 적용 코드](../../infra/team-server/deploy.sh#L19) · [요청 처리 방식 확인 코드](../../apps/api/app/modules/orchestration/store.py#L17) (열린 [PR #550](https://github.com/aio-final-2team/FinalProject_2Team/pull/550)의 파일 · 문서 작업본 미포함)
- **서비스 경로 비교 기준** · 제품 `9216abb4`·측정 도구 `39c6210e` 기준의 저장 결과예요. [서비스 경로 결과 1–5·31–53행](../../data/evaluation/agent_compare/2026-12-16-150/own-real/REPORT.md) (열린 [PR #554](https://github.com/aio-final-2team/FinalProject_2Team/pull/554)의 파일 · 문서 작업본 미포함)
- **복귀 조건의 확인 범위** · 복귀 판단 조건은 의사결정 기록·배포 코드에서 못 찾았어요. `infra/team-server/deploy.sh:19-38`

- **선택한 이유** · [의사결정 기록 · 구조-11](../결정_근거.md#L98)은 A·B 설계 선택, [구조-15](../결정_근거.md#L102)는 실제 서비스의 통합 QA 기준과 복귀 조건을 담고 있어요. 여기서 구조 번호는 의사결정 항목 ID예요.
- **그림의 배포 커밋 대조·설정 적용·복귀 화살표** · 커밋 기록과 Compose 적용은 `infra/team-server/deploy.sh:19-23,36`, 배포 버전 조회는 `apps/api/app/api/routes/qa_sandbox.py:107-114`, `a`·`legacy` 허용은 `apps/api/app/core/config.py:48-51`이에요. 커밋 불일치 뒤 기준을 맞추는 순서는 QA 작업 절차예요.
- **그림의 새 요청 확인·기존 요청 유지 화살표** · 새 요청 A 배정은 `apps/api/app/modules/requests/commands.py:104-114`, 기존 요청의 시작 방식 확인은 `apps/api/app/modules/orchestration/store.py:17-21`과 `apps/api/app/modules/requests/commands.py:124-138`이에요. 별도의 설계값 저장 칸 대신 A 배정 기록의 존재로 구분해요.
- **평가 전제와 우세 기준** · 별도 구현 비교도 완수율 차이 **0%p**로 사전 기준 **8%p**에 못 미쳤어요. 개발에 사용한 150개 상황으로 평가한 값이라 새 상황에서도 같은 성능이라고 단정하지 않아요. [평가 범위 18–21행](../Step3/에이전트_구조_비교/결과_보고.md#L18) · [사전 판정 규칙 117–125행](../Step3/에이전트_구조_비교/결과_보고.md#L117)

<details>
<summary>QA 기준 배포·설정·복귀 절차와 조회 명령</summary>

| 확인할 것 | 팀 서버에서 할 일 | 근거 |
|---|---|---|
| 기준 커밋 | **A 구조 변경을 모은 최신 커밋(2026-12-17 기준 `ad2958df`, 브랜치 `taewoong-a-switch-3`)**을 기준으로 삼아요. QA 도구가 켜진 서버(`QA_TOOLS=true`)의 `GET /api/v1/qa/info` 응답 `commit`과 대조해요. 꺼져 있으면 아래 컨테이너 조회 명령을 써요. | [의사결정 기록 · 구조-15](../결정_근거.md#L102) · `ad2958df` Git 기록 · `apps/api/app/api/router.py:18,37` · `apps/api/app/api/routes/qa_sandbox.py:107-114` · `apps/api/app/api/routes/qa_reset.py:14-23` |
| 실행 설정 | `infra/team-server/.env.server`에 **`AGENT_DESIGN=a`**를 적어 적용값과 복귀할 줄을 분명히 해요. Compose 기본값도 `a`예요. **Compose 없이 앱을 직접 실행하고 이 값을 비워 두면 `legacy`예요.** | [의사결정 기록 · 구조-15](../결정_근거.md#L102) · 설정 예시 `infra/team-server/.env.server.example:4` · `compose.yaml:13` · `infra/team-server/compose.server.yaml:9,32,41` · `apps/api/app/core/config.py:45-51` |
| 설정 적용 | 저장소 최상위에서 **`bash infra/team-server/deploy.sh`**를 실행해요. 이 명령은 현재 브랜치의 최신 코드를 가져오고 API·작업 처리기·주기 점검기의 설정을 반영해요. 배포 뒤 커밋을 다시 대조해요. | `infra/team-server/deploy.sh:9,14-23,36-38` · `infra/team-server/compose.server.yaml:9,32,41` |
| 처리 방식 확인 | API·작업 처리기·주기 점검기의 `AGENT_DESIGN`을 확인한 뒤 **새 보호자 요청**을 만들어요. 그 요청 ID의 `agent_dispatch` 배정 기록이 있으면 A, 없으면 이전 방식으로 시작한 요청이에요. | `apps/api/app/modules/requests/commands.py:104-114` · `apps/api/app/modules/orchestration/store.py:17-21` |
| 되돌리기 | 같은 줄을 **`AGENT_DESIGN=legacy`**로 고치고 위 배포 명령을 실행한 뒤 새 요청으로 확인해요. 이미 접수된 요청에 후속 메시지를 추가하면 설정 변경 뒤에도 접수 당시 방식을 유지해요. | `apps/api/app/core/config.py:48-51` · `infra/team-server/deploy.sh:22,36` · `apps/api/app/modules/requests/commands.py:124-138` · `apps/api/app/modules/orchestration/store.py:17-21` |

저장소 최상위에서 다음 조회 명령으로 API 컨테이너의 배포 커밋과 처리 설정을 확인해요. 명령 끝의 `api`를 `worker`·`beat`로 바꾸면 작업 처리기·주기 점검기의 적용값도 확인할 수 있어요. 조회가 비어 있으면 버전이나 설정이 확인된 것으로 보지 않아요. `compose.yaml:13,22-23` · `infra/team-server/compose.server.yaml:3-9,26-41`

```bash
docker compose --env-file infra/team-server/.env.server \
  -f compose.yaml -f infra/team-server/compose.server.yaml \
  exec -T api printenv GIT_SHA AGENT_DESIGN
```

`GET /api/v1/qa/info`는 `commit`을 보여주지만 `AGENT_DESIGN`은 보여주지 않아요. QA 도구가 꺼져 있으면 이 경로는 404예요. `apps/api/app/api/routes/qa_sandbox.py:107-121` · `apps/api/app/api/routes/qa_reset.py:14-23`

새 요청의 ID로 `agent_dispatch`에서 `source_kind='request'`·`source_id=요청 ID`인 행을 조회해요. 존재하면 `a`, 없으면 `legacy`라는 코드의 판정과 대조해요. 진행 중 요청의 후속 메시지도 같은 기록을 사용하므로, 되돌린 뒤에는 새 요청의 ID로 확인해야 해요. `apps/api/app/modules/orchestration/store.py:17-21` · `apps/api/app/modules/requests/commands.py:124-138`

배포 명령은 작업 폴더에 변경이 있으면 중단하고, 현재 브랜치를 `git pull --ff-only`로 갱신해요. 특정 커밋으로 자동 전환하는 명령은 아니므로 배포 후 기준 커밋을 다시 대조해요. `infra/team-server/deploy.sh:14-23`

</details>

<details>
<summary>A안·B안의 요청 유형별 완수 결과와 해석</summary>

## A안·B안은 완수 합계가 같아도 잘 처리한 요청 유형이 달라요

평가 상황 150개 × 설계마다 2번 = **설계마다 300번**이에요. 아래는 **완수 건수 / 시도 건수**이고, 굵은 값은 두 안의 차이가 4건 이상인 유형과 전체 합계예요. 출처는 [확정 원본 `kinds`·`done`](../../data/evaluation/agent_compare/2026-12-16-150/own-fixed/confirmed.json) (열린 [PR #546](https://github.com/aio-final-2team/FinalProject_2Team/pull/546)의 파일 · 문서 작업본 미포함)과 [설계 비교 보고서 57–65행 · PR #546](../Step3/에이전트_구조_비교/결과_보고.md#L57)이에요.

| 요청 유형 | A안 · 데이터별 분담 | B안 · 역할별 분담 |
|---|---:|---:|
| 문의·민원 | 42/50 | 41/50 |
| 여러 요청（원본 `복합`） | 37/60 | 39/60 |
| 상담 | 41/50 | **46/50** |
| 섞인 부탁·방해（원본 `섞임·간섭`） | **35/48** | 31/48 |
| 알림장 | 22/24 | 23/24 |
| 사진 공개 검토（원본 `포토`） | 17/18 | 18/18 |
| 행사 | **39/50** | 35/50 |
| **전체** | **233/300** | **233/300** |

‘여러 요청’은 점심 문의와 상담 신청처럼 한 글에 필요한 결과가 둘 이상인 상황이에요. ‘섞인 부탁·방해’에는 민원과 본행사 시간 확인이 섞이거나, 다른 날짜 정보에 흔들리지 않아야 하는 상황이 들어가요. 사진 유형은 사진별 공개 가능 여부와 근거를 검토하는 상황을 포함해요. [평가 상황 `X01`·`M01`·`P01`](../../data/evaluation/agent_compare/2026-12-16-150/cases.json)

**A는 ‘섞인 부탁·방해’와 행사에서 각각 4건, B는 상담에서 5건 더 완수했어요.** A의 감독 AI는 요청을 나눠 주고, 답변 담당은 기록을 읽어 답하며, 일정 담당은 상담 가능 시간을 찾아요. 문의에 상담 신청이 함께 들어왔는데 답변 담당이 감독에게 이를 넘기지 못하면 일정 담당의 후보가 빠질 수 있어요. [상담 약점 49행](../Step3/에이전트_구조_비교/결과_보고.md#L49) · [담당 구성 93–97행](../Step3/에이전트_구조_비교/결과_보고.md#L93)

여러 요청의 완수는 B가 2건 많지만, 요청 항목이 빠지거나 겹치거나 결과를 합칠 때 아이·반 등 대상과 카드 용도가 달라진 비율은 **A 8/60（13.33%）·B 15/60（25.00%）**예요. 이 비율은 자동 채점 점수의 `mix`·`mix_rate`이며 위 완수 확정값과 집계 근거를 구분해요. [원본 점수 `overall`·`categories.복합`](../../data/evaluation/agent_compare/2026-12-16-150/own-fixed/scores.json) (열린 [PR #546](https://github.com/aio-final-2team/FinalProject_2Team/pull/546)의 파일 · 문서 작업본 미포함) · `tools/eval_compare/score.py:112-125,175-208,263-264`

</details>

## 팀이 정할 것

통합 QA 담당·요청 처리 담당·배포 담당이 QA 중 어느 문제가 생기면 이전 방식으로 복귀할지 정해요. [의사결정 기록 · 구조-15](../결정_근거.md#L102) · `infra/team-server/deploy.sh:19-38`
