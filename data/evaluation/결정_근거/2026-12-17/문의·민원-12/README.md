단서 위치를 나눈 장문 30건에서 마지막 100자는 뒤쪽 정답 10건만 찾았고, 앞쪽·가운데 단서 20건은 놓쳤어요. [원본](results.json)

```mermaid
flowchart LR
  N0["넘어온 자료가 없는 긴 요청"] --> N1
  N1["양끝 공백 제거"] --> N2
  N2["앞·뒤 100자와 전체 대조"] --> N3
  N3["낱말 검색"] --> N4
  N4["정답 근거 포함 확인"]
```

| 검색 구간 | 앞 단서 10건 | 가운데 단서 10건 | 뒤 단서 10건 |
| --- | --- | --- | --- |
| 앞 100자 | 10 | 0 | 0 |
| 마지막 100자 | 0 | 0 | 10 |
| 전체 글 대조 | 10 | 10 | 10 |

**근거** A `apps/api/app/modules/documents/reply_service.py:95-101`의 실제 대체 검색 구간과 `apps/api/app/modules/documents/search.py:130-155`의 낱말 순위를 사용했어요. 도구의 100자 제한은 A `apps/api/app/modules/documents/tools.py:62-65`예요. [조건과 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

앞·가운데·뒤에 정답 단서를 둔 장문을 10건씩 만들고 같은 두 문서 조각에서 검색했어요. 마지막 100자는 현 경로, 앞 100자는 비교 구간, 전체 글은 오프라인 대조예요. 자료 조회 경계에 낱말 검색 함수를 연결했으며 DB 검색·벡터 검색·실제 문의의 단서 분포는 제외했어요. 전체 글은 도구의 100자 제한을 넘으므로 바로 적용할 운영안이 아니에요. [원본](results.json)

[발견] 마지막 100자에 없는 단서는 같은 자료가 있어도 못 찾을 수 있어요. 태웅이 앞·뒤 핵심 단서를 100자 안에 남기는 검색어 구성안을 정하고 같은 30건과 실제 문의로 비교해야 해요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`의 Python 3.12 시험 환경에서 공용 시험 서버 래퍼와 기준 판 작업 폴더를 인자로 넘겨요. 동시에 다른 측정을 시작하지 않아요. [실행 스크립트](run.sh) · [측정 코드](measure.py)

```bash
set -o pipefail
bash data/evaluation/결정_근거/2026-12-17/문의·민원-12/run.sh "${SHARED_TESTDB_WRAPPER:?}" "$PWD"
```

</details>
