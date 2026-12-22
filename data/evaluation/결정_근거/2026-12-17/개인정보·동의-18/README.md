외부 API의 기본 학습 제외와 원 안에서 얼굴 특징값으로 분류기를 학습하는 처리를 구분해야 해요. [대조 기록](sources.json)

```mermaid
flowchart LR
  N0["교사 업무에 쓰는 자료"] --> N1["글·음성과 얼굴 특징값의 목적 구분"]
  N1["글·음성과 얼굴 특징값의 목적 구분"] --> N2["외부 초안 작성과 원별 얼굴 찾기 대조"]
```

| 살펴본 경로 | 처리 목적과 확인 범위 | 근거 |
| --- | --- | --- |
| 글·사진과 원 기록 | 서비스 제공 범위에 한정하고 광고·학습, 아이 평가·진단을 제외한 초안이에요 | A `Docs/Step5/이용약관_초안.md:31–38,60–67` |
| 상담 음성·글 | 음성을 받아쓰고 가린 글로 요약을 만들며 상담 기록과 요약을 저장해요 | A `agents/consultations.py:21–45`, `apps/api/app/modules/consultations/notes.py:25–42,96–114` |
| 외부 API | 별도로 데이터 공유를 선택하지 않으면 제공사가 모델 학습·개선에 입력을 쓰지 않는 기본 정책이에요 | [데이터 관리 안내](https://developers.openai.com/api/docs/guides/your-data) (2026-12-17 확인) |
| 반 사진 | 원별 얼굴 특징값으로 분류기 가중치를 구하고 얼굴을 찾을 때 사용해요 | A `apps/api/app/core/class_photos.py:46–60`, `agents/photos/decide.py:13–21`, `agents/photos/org_model.py:30–56` |
| 흐림 확인 | 방침 초안의 P9에 사진 보관과 학습 여부가 확인 과제로 남아 있어요 | A `Docs/Step5/개인정보처리방침_초안.md:92–97,162` |

**근거**  A `ad2958df` · A `Docs/Step5/개인정보처리방침_초안.md:61`, `Docs/Step5/이용약관_초안.md:31-38,60-67` · 12/12 태웅 `6e4bec3be` · A `agents/photos/org_model.py:30–56` · [API 데이터 관리](https://developers.openai.com/api/docs/guides/your-data) (2026-12-17 확인) · [대조 기록](sources.json)

[출처 확인 기록](sources-verification.json)은 공개 응답의 URL·확인 날짜·지문과 대조한 범위를 담아요. 확인 날짜는 2026-12-17이에요.

<details>
<summary>대조 조건과 한계</summary>

[발견] 초안의 ‘AI 학습’이 원별 얼굴 찾기까지 포함하는지 문구만으로 구분하기 어려워요. 원별 모음이 바뀌면 아이를 구분할 가중치를 다시 구해요. 이용자 글로 외부 모델을 학습시킨다는 뜻은 아니에요. A `agents/photos/org_model.py:30–56` · `Docs/Step5/개인정보처리방침_초안.md:61`

[대조 기록](sources.json)은 문서와 코드의 목적 비교예요. 실제 전송·저장 이력 전수 점검, 외부 제공사 계정의 공유 선택 여부와 사진 보관 조건은 포함하지 않았어요. A `Docs/Step5/개인정보처리방침_초안.md:87,96,162`

</details>
