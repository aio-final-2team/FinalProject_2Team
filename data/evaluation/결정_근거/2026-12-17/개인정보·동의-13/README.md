번호가 있는 보호자의 신규 동의와 새 판 재동의는 각 10건 모두 문자를 요청했고 같은 판 중복과 번호 없는 계정은 0건이에요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["현행 동의 확인"] --> N1["새 자녀 동의 저장"]
  N1["새 자녀 동의 저장"] --> N2["휴대폰 번호 확인"]
  N2["휴대폰 번호 확인"] --> N3["모의 문자 요청"]
```

| 조건 | 제출 | 새 동의 이력 | 문자 요청 |
| --- | ---: | ---: | ---: |
| 처음 동의 | 10 | 10 | 10 |
| 구판만 보유 | 10 | 10 | 10 |
| 현행 판 재제출 | 10 | 0 | 0 |
| 번호 없는 시연 계정 | 10 | 10 | 0 |

**근거**  A `ad2958df` · #517, A `Docs/Step5/개인정보_법령_대조.md:42`, `apps/api/app/modules/consents/consents.py:27-46` · 12/12 태웅 #517 변경 표 · A `apps/api/app/core/sms.py:7–11` · [원본 결과](results.json)

2026-12-17 대조한 40개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

공용 PostgreSQL 16의 실행별 시험 DB에 판·항목별 중복 제약과 필요한 열을 만들었어요. 보호자 필수 7개를 제출하고 완료 여부, 새 이력, 문자 표시와 모의 발송 함수 호출 수를 대조했어요. 수신 여부는 확인할 수 없어요. [시험 코드](measure.py) · [결과](results.json) · A `apps/api/app/core/consents.py:19–38`, `apps/api/app/core/sms.py:7–11`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 공용 시험 DB 래퍼가 실행별 DB를 만들고 종료 때 지워요. 운영 환경이 제공하는 `YUCHION_TESTDB_WRAPPER`와 `YUCHION_TEST_PRIORITY_FILE` 경로를 사용해요. 우선 시험 표가 있으면 없어질 때까지 기다려요. [실행 파일](run.sh) [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bash data/evaluation/결정_근거/2026-12-17/개인정보·동의-13/run.sh 2>&1 | sed 's/^/[TEST] /'
```

</details>
