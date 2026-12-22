가상 가입 60건에서 오입력 한도를 5회로 두면 만료 3·5·10분에 각각 44·32·20건이 다시 발급받았어요. [측정 결과](results.json)

```mermaid
flowchart LR
  A["가상 가입 60건"] --> B["인증번호 발급"]
  B --> C["입력 시각과 오입력 수 적용"]
  C --> D["만료 또는 잠금"]
  D --> E["한 번 재발급"]
  C --> F["인증 성공"]
```

| 만료 시간(분) | 오입력 한도(회) | 만료 | 잠금 | 재요청 / 60건 | 재요청률 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 3 | 40 | 8 | 48 | 80.0% |
| 3 | 5 | 40 | 4 | 44 | 73.3% |
| 5 | 3 | 25 | 14 | 39 | 65.0% |
| 5 | 5 | 25 | 7 | 32 | 53.3% |
| 10 | 3 | 10 | 20 | 30 | 50.0% |
| 10 | 5 | 10 | 10 | 20 | 33.3% |

**근거**  A `apps/api/app/core/signup.py:73–95`에서 발급 한도와 만료를 검사해요. 한 번호에서 5회 틀리면 잠기고 한 시간에 받을 수 있는 인증번호도 5개예요. A `apps/api/app/core/constants.py:8–10`과 `apps/api/app/modules/accounts/accounts.py:151–177`에서 두 횟수를 따로 적용해요. 표는 [원본 결과](results.json)에서 가져왔어요.

<details>
<summary>시험 조건과 해석 범위</summary>

대기 시간 12개와 오입력 0·1·2·3·5회를 교차해 60건을 만들었어요. 대기 시간에 맞춰 시계를 옮긴 뒤 같은 시각에 오입력과 정답을 차례로 넣었어요. 만료 경계와 정확히 같은 시각에도 만료돼요. [시험 코드](measure.py#L7-L23) · A `apps/api/app/core/signup.py:81–95`

만료 또는 잠금 때만 한 번 다시 발급받았어요. 각 조합을 두 번 실행해 건별 결과가 같은지 확인했어요. 표는 한 번의 건수예요. 가입 함수만 실행해 문자 발송과 DB 저장을 생략했어요. [시험 코드](measure.py#L23-L47)

만료와 잠금을 고르게 살펴보려고 경계에 표본을 집중했어요. 실제 이용자 재요청률이나 안전성을 추정할 수 없어요. 시간당 발급 한도·초대·가입 실패 제한·접속 유지 시간은 비교하지 않았어요. [입력과 비교 조건](measure.py#L7-L16) · A `apps/api/app/core/constants.py:8–13`, `apps/api/app/core/invites.py:11–15,28–35`, `apps/api/app/core/config.py:111–117`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 Python 3.12 환경으로 실행해요. 프로젝트의 API 시험 환경을 사용해요. [시험 코드](measure.py#L1-L16)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/개인정보·동의-6/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
