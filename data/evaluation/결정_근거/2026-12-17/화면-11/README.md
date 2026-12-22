AI 사용 안내와 ‘온’ 표시는 날짜가 남은 팀 결정이며, 이용자의 식별 성공률은 아직 없어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["약관 초안에서 AI 사용을 알려요"]
  N0 --> N1["교사 화면에 온 표시를 붙여요"]
  N1 --> N2["이용자의 식별은 따로 확인해요"]
```

| 결정 날짜 | 담당 | 정한 내용 | 기록 |
| --- | --- | --- | --- |
| 2026-12-04 | 성주 | 온 심볼·이름·설명 구성 | 6a6aa706 |
| 2026-12-07 | 성주 | 표시 크기·AI 이름 통일 | 2de8266b |
| 2026-12-12 | 태웅 | 약관 초안의 생성형 AI 안내와 온 표시 | 6e4bec3b |

**근거**  A `Docs/Step5/이용약관_초안.md:3,18-21`에 날짜·작성자·안내 문장이 있어요. A `apps/web/src/components/AiNote.tsx:5-6,12-19,54-60,70-75`에 성주가 정한 구성이 있어요. [작성자·시각·코드 원문](sources.json)

<details>
<summary>조건과 해석 범위</summary>

A의 `Docs`·`data/evaluation` 문서와 CSV에서 관련 기록을 찾았어요. [검색 범위와 일치 문장](search.json)

약관은 초안이에요. 교사 화면용 공통 표시 부품을 확인했으며 모든 화면이나 가입 안내가 이 문장으로 적용됐다는 뜻은 아니에요. A `apps/web/src/domain/consent.ts:11-13`의 가입 동의 문장은 별도예요. 교사·보호자 각 5명의 인지율 자료는 못 찾았어요. 태웅이 표시 유무별로 AI 작성 부분을 식별하는지 확인할 수 있어요. [범위 대조](sources.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. [수집 코드](collect.py)로 고정 판의 문서와 세 커밋의 작성자·날짜를 읽어요. 코드의 표시 선택과 실제 사용자 인지율을 구분해요. [결정 기록](results.json)

고정 판 저장소 최상위에서 실행해요. [수집 코드](collect.py)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 python data/evaluation/결정_근거/2026-12-17/화면-11/collect.py 11
```

</details>
