30초는 조회 결과의 최신성 기준이고, 주기적으로 다시 읽는 간격은 화면별 별도 설정이에요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["화면에서 자료를 열어요"]
  N0 --> N1["최신성 시간을 확인해요"]
  N1 --> N2["열기·재연결 때 다시 읽어요"]
```

| 구분 | 공식 기본값 | A 설정 |
| --- | --- | --- |
| 최신성 | 0초 | 30초 |
| 실패 뒤 재시도 | 브라우저에서 3회 | 1회 |
| 반 사진 | 조회별 설정 가능 | 재시도 없음 |
| 보호자 홈 버스 | 주기 별도 설정 | 30초 |

**근거**  A `apps/web/src/app/Providers.tsx:13`, `apps/web/src/api/classPhotos.ts:14,22`, `apps/web/src/features/parent/ParentHome.tsx:168`을 공식 5.76.1 [기본값](https://raw.githubusercontent.com/TanStack/query/v5.76.1/docs/framework/react/guides/important-defaults.md)·[조회 옵션](https://raw.githubusercontent.com/TanStack/query/v5.76.1/docs/framework/react/reference/useQuery.md)과 대조했어요. 확인 날짜는 2026년 12월 17일이에요. [출처와 코드](sources.json)

<details>
<summary>조건과 해석 범위</summary>

A의 `Docs`·`data/evaluation` 문서와 CSV에서 관련 기록을 찾았어요. [검색 범위와 일치 문장](search.json)

공식 문서는 자료를 최신으로 보는 시간, 사용하지 않는 캐시를 보관하는 시간, 주기 조회를 별도 옵션으로 설명해요. 30초가 지나도 다시 읽는 계기 없이 변경이 보인다고 보장하지 않아요. 실제 사용자 재방문·실패·변경 시각 자료는 못 찾았어요. 성주가 같은 사용 동선에서 10·30·60초별 호출 수와 변경 표시 지연을 비교할 수 있어요. [공식 문서 원본](useQuery.md) · [설정 원본](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. [수집 코드](collect.py)에 저장된 공개 URL과 고정 판 파일을 읽어 `sources.json`과 대조해요. 공식 문서의 기본값은 현재 제품에 지정한 30초·1회의 최적성을 뜻하지 않아요. [수집 결과](results.json)

고정 판 저장소 최상위에서 실행해요. [수집 코드](collect.py)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 python data/evaluation/결정_근거/2026-12-17/화면-4/collect.py 4
```

</details>
