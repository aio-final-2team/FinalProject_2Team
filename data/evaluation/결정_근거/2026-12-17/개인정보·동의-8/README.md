모의 응답이 읽기 한도를 넘기면 해당 단계가 중단되고, 토큰 요청이 끊기면 사용자 조회를 하지 않아요. 가상 지연 25쌍 중 두 요청을 마친 경우는 한도 5초에서 4건, 10초에서 16건이에요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["복귀 주소 대조"] --> N1["토큰 요청"]
  N1["토큰 요청"] --> N2["사용자 조회"]
  N2["사용자 조회"] --> N3["로그인 정보 반환"]
```

| 읽기 한도 | 토큰 단계 중단 | 조회 단계 중단 | 두 단계 완료 |
| --- | ---: | ---: | ---: |
| 5초 | 15 | 6 | 4/25 (16%) |
| 10초 | 5 | 4 | 16/25 (64%) |

**근거**  A `ad2958df` · A `apps/api/app/core/kakao.py:16-33,42-50` · [카카오 로그인](https://developers.kakao.com/docs/ko/kakaologin/rest-api) · [HTTPX 시간 제한](https://www.python-httpx.org/advanced/timeouts/) (2026-12-17 확인) · [원본 결과](results.json)

[출처 확인 기록](sources-verification.json)은 공개 응답의 URL·확인 날짜·지문과 대조한 범위를 담아요. 확인 날짜는 2026-12-17이에요.

2026-12-17 대조한 50개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

[시험 코드](measure.py)에서 각 단계가 한 번에 응답한다고 놓고 1·4·6·9·11초를 교차했어요. 제품이 두 번 모두 10초를 넘기는지 확인하고 모의 응답 쪽에서 비교 한도를 적용했어요. 토큰 단계가 끊기면 조회하지 않아요. 실제 통신·수신 속도는 재지 않았어요. [결과](results.json)

[카카오 로그인 안내](https://developers.kakao.com/docs/ko/kakaologin/rest-api)는 복귀 주소와 인가 코드 전달을 설명해요. [HTTPX 시간 제한](https://www.python-httpx.org/advanced/timeouts/)에서 읽기 제한은 다음 데이터 조각을 기다리는 시간이에요. 총 소요 시간이나 카카오 권장값으로 볼 수 없어요. 두 자료 모두 2026-12-17에 확인했어요.

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 가상 입력을 사용해요. [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python data/evaluation/결정_근거/2026-12-17/개인정보·동의-8/measure.py 2>&1 | sed 's/^/[TEST] /'
```

</details>
