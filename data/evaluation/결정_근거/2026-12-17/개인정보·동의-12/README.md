가상 보호자는 담당자의 승인 뒤에만 자녀와 연결됐어요. 원 10곳에서 역할별로 정상 10건을 승인하고 정보가 다른 10건을 거절했어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["원 명단과 사업자 대조"] --> N1["원장이 교사 초대"]
  N1["원장이 교사 초대"] --> N2["보호자 초대와 생일 대조"]
  N2["보호자 초대와 생일 대조"] --> N3["승인 후 자녀 연결"]
```

| 역할 | 정상 | 불일치 항목 | 거절 | 정상·불일치 처리 시간 중앙값(µs) |
| --- | ---: | --- | ---: | ---: |
| 원장 | 10 | 대표자 이름 | 10 | 1449.5 · 1386 |
| 교사 | 10 | 초대받은 번호 | 10 | 75.5 · 55.5 |
| 보호자 | 10 | 아이 생년월일 | 10 | 209 · 41 |

**근거**  A `ad2958df` · A `Docs/Step5/개인정보처리방침_초안.md:106`, `apps/api/app/core/business_verifier.py:25-42`, `apps/api/app/modules/accounts/README.md:5-17` · A `Docs/Step1/기획서.md:182` · `apps/api/app/modules/accounts/invites.py:102–113,157–195` · [원본 결과](results.json)

2026-12-17 대조한 60개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

[시험 코드](measure.py)에서 가상 명단의 미개설 원 10곳을 골라 메모리 저장소를 원마다 비웠어요. 보호자는 요청 때 연결되지 않았고 담당 교사 5건과 담임이 없는 원의 원장 5건을 즉시 승인한 뒤 연결됐어요. 처리 시간에는 실제 사람의 대기·국세청 통신·문자 전달이 빠져요. [결과](results.json) · A `apps/api/app/mock/onboarding.py:27–41`, `apps/api/app/mock/invites.py:98–165`

담임 부재 조건은 알림 수신자를 고를 때 써요. 원장에게는 같은 원의 대기 요청을 조회하고 승인하는 경로도 있어요. A `apps/api/app/modules/accounts/invites.py:27–32,102–113,157–195`, `apps/api/app/modules/accounts/onboarding.py:108–116`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 가상 입력을 사용해요. [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/개인정보·동의-12/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
