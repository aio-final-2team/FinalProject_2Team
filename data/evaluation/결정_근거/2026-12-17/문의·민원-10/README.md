기존 경로는 늦게 끝날 정상 작업도 대기 한도를 넘으면 빈 카드로 먼저 넘겨요. 예외는 즉시 인계하고, 전달되지 않은 요청은 접수 5분을 넘긴 점검에서 한 번 재전달한 뒤 5분 더 카드가 없으면 인계해요. [원본과 집계](results.json) · [원본 대조](verification.json)

```mermaid
flowchart TD
  A["보호자 문의 접수"] --> B{"작업이 전달됐나요?"}
  B -->|예| C{"대기 한도 안에 끝났나요?"}
  C -->|정상 완료| D["초안 카드"]
  C -->|시간 초과나 예외| E["담임의 빈 카드"]
  B -->|아니요| F["접수 5분 초과 점검"]
  F --> G["한 번 재전달"]
  G --> H["다시 5분간 카드 없음"]
  H --> E
```

| 대기 한도 | 지연 30건 중 초안 완료 | 완료 예정이지만 먼저 인계 | 실패 30건의 예외 인계 | 최종 카드 누락·추가 카드 | 근거 |
| --- | --- | --- | --- | --- | --- |
| 90초 | 4건 | 26건 | 30건 | 각각 0건 | [3회 원본](results.json) |
| 180초 | 9건 | 21건 | 30건 | 각각 0건 | [3회 원본](results.json) |
| 300초 | 15건 | 15건 | 30건 | 각각 0건 | [3회 원본](results.json) |

각 행의 값은 세 번 모두 같았어요. 한도마다 지연 30건과 실패 30건을 세 번씩 실행해 총 540건이에요. ‘먼저 인계’는 나중에 정상 완료할 예정인 대역이 한도를 넘겨 빈 카드가 생긴 경우예요. 담임이 실제로 불필요한 일을 했다는 뜻은 아니에요. [30개 지연 시각과 집계](results.json) · [대조 스크립트](verify.py)

| 점검 시각 | 카드 없는 요청 30건의 재전달 누계 | 카드 수 | 근거 |
| --- | --- | --- | --- |
| 접수 뒤 정확히 5분 | 0회 | 각 0개 | [점검 원본](results.json) |
| 접수 뒤 5분을 0.001초 넘김 | 각 1회 | 각 0개 | [점검 원본](results.json) |
| 재전달 뒤 5분에서 0.001초 모자람 | 각 1회 | 각 0개 | [점검 원본](results.json) |
| 재전달 뒤 정확히 5분 | 각 1회 | 각 1개, 빈 카드 | [점검 원본](results.json) |
| 접수 뒤 15분에 다시 점검 | 각 1회 | 각 1개 유지 | [점검 원본](results.json) |

위 점검도 30건씩 세 번, 총 90건을 실행했어요. 마지막에는 모두 담당 교사의 빈 카드와 `card_missing` 인계 이력이 하나씩 남았어요. 점검을 반복해도 전송과 카드가 늘지 않았어요. [90건의 시각별 저장 결과](results.json) · [대조 결과](verification.json)

**근거** A `ad2958df`의 `apps/api/app/modules/requests/runner.py:90-119`는 기존 경로에서 180초를 기다린 뒤 시간 초과와 예외를 구분해요. 같은 파일 `122-164`는 카드 없는 요청의 재전달과 인계를 맡고 A 배정은 건너뛰어요. `Docs/Step2/API_설계_문서.md:29`도 늦은 초안은 손대지 않은 빈 카드에만 채운다고 설명해요. 담당은 태웅이며 180초 상수의 작성 기록은 `86d27a793`이에요. [측정 코드](measure.py) · [제품 파일 해시](results.json)

<details>
<summary>어디까지 확인했나요?</summary>

강도는 **측정(가상 분포)**예요. 지연은 30~720초 사이 30개 시각을 직접 골랐고, 실패는 1~30초에 예외가 나도록 지정했어요. `ScheduledFuture`가 실제 기다림을 대신해요. 한도와 같은 시각에 완료한 경우는 완료로 정했으므로 실제 스레드의 경계 경합은 재지 않았어요. [완료 예정 시각과 대역](measure.py) · [입력 전체](results.json)

실행기의 분기, 요청·카드·이력의 저장과 재전달 판정은 제품 코드를 사용했어요. DB는 공용 시험 서버의 포트 55433에 실행별로 만든 DB이고, 중앙 업무 DB는 사용하지 않았어요. 실제 모델과 외부 서비스 호출은 0회예요. [접속 조건과 설정](measure.py) · [실행 로그](run.log)

정상 경로의 답은 기본 모의 초안이에요. 시간 초과 뒤 모델이 계속 실행되는 과정이나 실제 응답 속도·비용·담임 부담은 이 540건에 포함하지 않았어요. 실제 스레드에서 늦은 초안이 빈 카드에 채워지는지, 에이전트가 낸 시간 초과 예외가 `ai_failed`로 구분되는지, 재전달 시각이 저장되는지는 기존 관련 시험 세 개로 따로 확인해요. [기존 시험 로그](focused.log) · A `tests/integration/db/test_request_lock_timeout.py:148-169,225-231` · A `tests/integration/db/test_r2fix_c.py:84-97`

점검 시각은 직접 주입했어요. 주기 실행의 대기, 작업자 재시작, 전송 오류, 교사 수정 뒤 도착하는 초안은 이 비교의 대상이 아니에요. A 배정과 승인 그래프 복구도 별도 점검 대신 대역으로 비워 두었어요. A의 선점 만료 복구는 구조-14에서 다뤄요. [점검 코드](measure.py) · [구조-14](../구조-14/README.md)

[발견] 한도를 늘리면 이 분포의 선행 인계는 줄지만 기다리는 시간도 늘어요. 180초가 적절한지는 못 정했어요. 태웅이 실제 요청의 완료·인계 시각과 늦은 초안 사용 여부를 모아 비교해야 해요. 인계 안내문은 3분으로 고정돼 있어 한도 변경안에는 안내문 대조도 필요해요. [원본 집계](results.json) · A `apps/api/app/modules/requests/runner.py:21-27,95-119`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`의 측정용 작업 트리와 공용 시험 DB 래퍼를 사용해요. `EVIDENCE_DIR`에는 이 폴더의 위치, `MEASUREMENT_WORKTREE`에는 측정용 작업 트리, `TESTDB_WRAPPER`에는 관리자의 공용 `yc_a_switch/mgr/testdb.sh` 위치를 넣어요. 제품 파일은 고치지 않고 아래 임시 측정 파일만 복사해요. [접속·기준 판 검사](measure.py)

```bash
set -o pipefail
cp "$EVIDENCE_DIR/measure.py" "$MEASUREMENT_WORKTREE/tests/integration/db/test_ledger_p15.py"
LEDGER_OUTPUT="$EVIDENCE_DIR" systemd-run --scope -p CPUQuota=200% -p CPUWeight=20 \
  nice -n 10 bash "$TESTDB_WRAPPER" "$MEASUREMENT_WORKTREE" \
  tests/integration/db/test_ledger_p15.py -q -s 2>&1 |
  sed -u 's/^/[TEST] /' | tee "$EVIDENCE_DIR/run.log"
rm -- "$MEASUREMENT_WORKTREE/tests/integration/db/test_ledger_p15.py"
python3 "$EVIDENCE_DIR/verify.py"
```

원본만 대조할 때는 마지막 줄만 실행해요. `verification.json`에는 측정 스크립트·원본·실행 로그의 SHA-256이 남아요. [대조 코드](verify.py) · [대조 결과](verification.json)

</details>
