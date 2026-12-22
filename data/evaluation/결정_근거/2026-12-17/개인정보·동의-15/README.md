모의 계정은 비밀번호를 다시 입력해야 탈퇴할 수 있고, 마지막 원장은 재확인 뒤에도 보류됐어요. 보호자 5명과 후임이 있는 원장 5명은 탈퇴했어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["앱 탈퇴 요청"] --> N1["비밀번호 재확인"]
  N1["비밀번호 재확인"] --> N2["다른 활성 원장 확인"]
  N2["다른 활성 원장 확인"] --> N3["탈퇴 시 동의 삭제"]
```

| 계정 | 비밀번호 생략 시 보류 | 재확인 뒤 완료 | 재확인 처리 시간 중앙값(µs) | 계정별 남은 동의 |
| --- | ---: | ---: | ---: | ---: |
| 일반 보호자 | 5/5 | 5/5 | 2650915 | 0 |
| 마지막 원장 | 5/5 | 0/5 | 717554 | 3 |
| 후임이 있는 원장 | 5/5 | 5/5 | 3566166 | 0 |

**근거**  A `ad2958df` · A `Docs/Step5/개인정보처리방침_초안.md:121-125`, `apps/api/app/core/signup.py:61-70`, `apps/api/app/modules/accounts/accounts.py:98-107` · A `apps/api/app/mock/accounts.py:79–122` · [원본 결과](results.json)

2026-12-17 대조한 30개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

A 메모리 저장소에 필수 동의가 있는 계정 15개를 각각 준비했어요. 비밀번호를 생략한 뒤 올바른 값을 넣어 계정·소속 활성 상태와 남은 동의 수를 대조했어요. 후임 계정은 활성 상태로 남았어요. 표의 시간은 함수 호출부터 반환 또는 거절까지로, 실행 환경과 최초 모듈 로딩의 영향을 받아요. 실제 앱 조작·후임을 구하는 시간·DB와 글별 공개 해제는 제외했어요. [시험 코드](measure.py) · [결과](results.json) · A `apps/api/app/mock/accounts.py:79–122`

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 가상 입력을 사용해요. [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/개인정보·동의-15/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
