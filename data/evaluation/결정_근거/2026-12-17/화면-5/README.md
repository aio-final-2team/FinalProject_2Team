사진 주소는 같은 조회 키에서 재사용하며, 사용하지 않는 조회 캐시의 보관 시간을 10분으로 정했어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["앨범에서 사진을 열어요"]
  N0 --> N1["같은 사진 주소를 재사용해요"]
  N1 --> N2["미사용 캐시는 10분 뒤 정리해요"]
```

| 옵션 | 공식 5.76.1 의미 | A 값 |
| --- | --- | --- |
| 최신성 | 시간이 지나 오래된 것으로 보는 기준 | 무한 |
| 미사용 캐시 | 기본 5분 뒤 정리 | 10분 |
| 사진 반환 | 제품이 파일을 받아 만드는 값 | 브라우저 임시 주소 |

**근거**  A `apps/web/src/api/feed.ts:57`·`apps/web/src/api/client.ts:144-152`와 공식 [조회 옵션](https://raw.githubusercontent.com/TanStack/query/v5.76.1/docs/framework/react/reference/useQuery.md)을 대조했어요. 확인 날짜는 2026년 12월 17일이에요. [공식 원본](useQuery.md) · [코드와 URL](sources.json)

<details>
<summary>조건과 해석 범위</summary>

A의 `Docs`·`data/evaluation` 문서와 CSV에서 관련 기록을 찾았어요. [검색 범위와 일치 문장](search.json)

공식 문서상 무한 최신성은 시간이 지나서 생기는 자동 재조회를 줄이며, 캐시 정리는 마지막 사용이 끝난 뒤의 시간이에요. 앨범 화면을 계속 쓰는 동안 10분마다 사진을 지운다는 뜻은 아니에요. 재방문 간격·재다운로드량·브라우저 메모리 측정은 못 찾았어요. 태웅이 1·5·10분의 캐시 보관 시간을 같은 동선에서 비교해요. [공식 원본](useQuery.md) · [제품 설정](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. [수집 코드](collect.py)의 고정 버전 공개 URL을 읽고 `sources.json`의 해시와 대조해요. 조회 캐시 정리만으로 임시 사진 주소의 실제 메모리 해제량을 알 수는 없어요. [제품 반환과 설정](sources.json)

고정 판 저장소 최상위에서 실행해요. [수집 코드](collect.py)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 python data/evaluation/결정_근거/2026-12-17/화면-5/collect.py 5
```

</details>
