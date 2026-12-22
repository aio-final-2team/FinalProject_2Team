담당자가 작업과 메모를 같은 PR에 올리고 지혜가 원본에 모으는 방식은 11월 18일 태웅이 문서에 남긴 팀 운영 결정이에요. [원본](sources.json)

```mermaid
flowchart LR
  N0["담당자가 피드백 확인"] --> N1
  N1["작업과 자기 폴더 메모를 같은 PR에 기록"] --> N2
  N2["지혜가 반영할 문장 확인"] --> N3
  N3["기획서·일정 원본에 반영"]
```

| 결정한 역할 | 문서에 남긴 일 | 위치 |
| --- | --- | --- |
| 담당자 | 작업과 자기 폴더 메모를 같은 PR에 기록 | 15줄 |
| 지혜 | 메모를 모아 기획서·일정·보드 반영 | 16줄 |
| 원본 편집 담당 | 기획서·일정 원본은 지혜가 편집 | 19줄 |

**근거** 태웅, 2026-11-18 11:53:51 +09:00, 커밋 `215e3c6f4`, A `Docs/Feedback/README.md:15-19`예요. [결정 기록](sources.json)에 날짜·담당·문서 줄을 담았어요. [조건과 원본](sources.json)

<details>
<summary>조건과 해석 범위</summary>

`git blame`으로 15·16·19줄의 작성 커밋을 확인하고 그 커밋의 작성자·날짜·본문을 대조했어요. 반영 지연과 충돌이 실제로 줄었다는 측정은 없어요. 메모 20건의 등록·반영 시각과 직접 편집 대조군도 확보하지 않았어요. 이 줄의 강도는 운영 규칙의 결정 기록에 한정해요. [원본](sources.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`에서 `git show 215e3c6f4 -- Docs/Feedback/README.md`와 `git blame -L 15,19 ad2958df -- Docs/Feedback/README.md`를 대조해요. [원본](sources.json)

</details>
