# 교사의 AI 알림장 수정·검수 부담

**AI 초안 뒤에도 교사는 본문 수정·검사 지적 처리를 거쳐, 아이별 내용 확정인 ‘확인’과 반 전체 ‘발송’을 따로 결정해요.** [^확인]

```mermaid
flowchart TD
    A["초안 생성·자동 검사 후 저장"] -->|아이 상세를 열어요| B["아이별 교사 미리보기<br/>보호자에게 이렇게 보여요"]
    B -->|수정·미해결 지적| C["본문 수정·지적별 해결<br/>문구 수정·문장 빼기·유지 등<br/>저장하면 기존 확인 해제"]
    C -->|교사가 재확인| B
    B -->|미해결 0건·교사 확인| F["아이별 확인 완료<br/>발송 준비 상태"]
    F -->|발송 전 재수정| C
    L["반 목록에서 지적 없는<br/>초안 묶음 훑어보기"] -->|아이마다 확인 요청| F
    F -->|교사가 따로 열어요| P["아래 그림의 반 발송 미리보기"]
```

두 그림은 **반의 하루 기록이 등록된 알림장의 저장 → 아이별 검토 → 반 발송** 범위예요. [검수·승인 흐름](../시스템_설명/검수_승인_흐름.md)의 ① 분류·마감 → ② 작성 → ③ 검사 이후를 다루며, 공통 흐름의 **⑥ 업무 화면 검토·⑦ 실행**에 해당하는 교사 결정을 확대해요. 화면의 ‘보호자에게 이렇게 보여요’는 교사용 미리보기예요. [^확인]

위 그림은 **아이마다 내용을 확정하는 과정**, 아래 그림은 **반 전체를 보내는 과정**이에요. 묶음 확인도 서버에는 아이마다 확인을 요청해요. 차단 뒤 재생성은 교사가 따로 선택하며, 성공했을 때 저장된 글을 다시 검토해요. 근거 ③·④에 대응해요. [^확인]

```mermaid
flowchart TD
    P["반 전체 발송 미리보기"] -->|N명에게 보내기 선택| G{"반 생성 성공·글 누락 없음<br/>미발송 글은 모두 확인<br/>미해결 지적 0건·본문 구조 유효?"}
    G -->|모두 충족| I["발송 상태·보호자 알림 등록"]
    G -->|미확인·미해결·형식 오류| B["발송 차단<br/>위 그림의 아이별 검토로 돌아가요"]
    G -->|작성 실패·글 누락| H["발송 차단<br/>반 작업 상태 재확인"]
    H -->|발송한 글이 없고 교사가 선택| R["같은 입력으로 다시 만들기 요청"]
    H -->|발송한 글이 하나라도 있음| X["재생성 요청 차단"]
    R -->|생성 성공 후 저장된 글 검토| B
```

**‘확인’·‘발송’은 두 종류 결정이며 클릭 두 번을 뜻하지 않아요.** 묶음 확인은 지적 없는 초안을 대상으로 아이마다 요청해요. 발송 시점에는 서버가 미발송 글의 확인·지적 상태를 다시 검사해요. ‘본문 구조’는 항목·본문·출처의 형식 검사이고, 사실 정확성을 보장하는 검사는 아니에요. 두 그림의 경로별 근거는 아래 ③·④예요. [^확인] · `apps/api/app/core/note_content.py:8-12` · `apps/api/app/api/schemas/actions.py:149-190`

| 장면 | 기존 교사 업무(가정) | AI 초안 생성 후 동작 | 줄거나 늘어날 수 있는 작업(가정) | 코드 근거(AI 초안 후 동작) |
|---|---|---|---|---|
| 알림장 양식 | 평소 인사·항목 순서가 있는 양식으로 쓴다고 가정해요. | ‘오늘 하루·아이별 내용·준비물·식사’ 등을 저장된 순서로 읽고, ‘고치기’에서 항목 본문을 수정·저장해요. 준비물은 저장 시 재배치될 수 있어요. | 메모를 문장으로 쓰는 작업은 줄 수 있지만, 평소 양식에 맞춰 인사·구성을 고칠 수 있어요. | 생성·재배치: `agents/graphs/daily_note.py:166-176,539-544` · `apps/api/app/modules/daily_notes/runner.py:432,454-467` / 표시·수정: `apps/web/src/features/notes/NoteDetail.tsx:168-173,318-354` · `apps/api/app/modules/daily_notes/notes.py:410-437` |
| 보호자 문의 답변과 알림장의 말투 | 업무마다 다른 어조를 쓴다고 가정해요. | 말투 기억(과거 답변 수정에서 추출한 문체 지침)을 같은 함수로 읽어요. 문의는 반에서 담임을 우선해 고른 교사, 알림장은 입력 작성자 기준이에요. 같은 기관·교사라면 같은 조회 대상이에요. | 기억이 맞으면 표현 수정이 줄 수 있고, 업무별 선호와 다르면 다시 고칠 수 있어요. | 조회: `apps/api/app/modules/memories/memories.py:40-44` / 문의: `apps/api/app/modules/requests/graph_agent.py:48-61,117-126` · `apps/api/app/modules/documents/answer.py:118-140` / 알림장: `apps/api/app/modules/daily_notes/runner.py:123-138` |
| 교사가 켠 답변 규칙 | 업무별 안내 원칙을 직접 챙긴다고 가정해요. | 답변 규칙은 교사가 활성화한 문의 답변 원칙이에요. 문의는 이를 읽고, 알림장 생성의 AI 입력에는 말투 기억을 넣고, 아이 돌봄 메모는 넣지 않아요(2026-12-23). 답변 규칙을 넣는 연결은 없어요. | 문의 규칙이 알림장에도 적용되길 기대한다면 직접 대조하는 작업이 남을 수 있어요. | 규칙: `apps/api/app/modules/memories/memories.py:251-258` / 문의: `apps/api/app/modules/requests/graph_agent.py:114-126` · `apps/api/app/modules/documents/answer.py:118-140` / 알림장: `apps/api/app/modules/daily_notes/runner.py:123-138` · `agents/graphs/daily_note.py:318-334` |
| 같은 표현을 다시 수정 | 자주 고친 표현을 다음 작성에 반영한다고 가정해요. | 문의 답변 초안을 고쳐 승인하면 조건에 따라 말투 지침 추출을 시도해요. 알림장 수정은 편집·확인 이력으로 남아요. | 알림장 수정이 다음 날 말투에 자동 반영된다고 볼 수 없어요. | 문의: `apps/api/app/modules/cards/cards.py:423-428` · `apps/api/app/modules/memories/memories.py:74-102` / 알림장: `apps/api/app/modules/daily_notes/notes.py:402-523` · `apps/api/app/modules/daily_notes/events.py:10-26` · `apps/api/app/modules/daily_notes/runner.py:123-138,337-341` |
| 자동 검사 지적 처리 | 글의 사실·표현을 직접 확인한다고 가정해요. | 검사 AI와 코드가 메모 밖 내용·다른 아이 이야기·누락 등을 짚어요. 지적 종류에 따라 문구 수정·문장 빼기·유지 등을 선택해 해결하고, 미해결이 없어야 확인돼요. | 읽을 곳을 좁혀 줄 수 있지만 잘못 짚은 지적(오탐)도 판단해야 해요. 이 경로에는 지적별 오탐 판정·처리 이유를 따로 남기지 않아, 해결 건수만으로 오탐을 셀 수 없어요. | 생성: `agents/graphs/daily_note.py:101-107,226-257,376-406` / 처리: `apps/web/src/features/notes/NoteDetail.tsx:124-173,403-412` / 저장·이력: `apps/api/app/modules/daily_notes/notes.py:415-436` · `apps/api/app/modules/daily_notes/events.py:19-26` |
| 아이별 확인과 반 발송 | 자기 글을 확인하고 전달한다고 가정해요. | 아이별 상세에서 확인하거나 반 목록에서 지적 없는 초안을 묶음 확인해요. 별도 반 발송 미리보기에서 발송을 요청하며, 준비되지 않은 글이 있으면 반 전체 발송을 막아요. | 내용 확정·발송 판단이 남아요. 실제 클릭 수는 수정·지적 처리·미리보기 동선에 따라 달라요. | 개별 확인: `apps/web/src/features/notes/NoteDetail.tsx:182-203` · `apps/api/app/modules/daily_notes/notes.py:415-428` / 묶음·발송: `apps/web/src/features/notes/NotesPage.tsx:536-554,567-589,780-842` · `apps/api/app/modules/daily_notes/notes.py:481-509` · `apps/api/app/core/note_content.py:8-12` |

다음 그림은 **말투 지침이 생기는 곳과 다음 작성에 쓰이는 곳**이에요. 말투는 같은 기관·교사별로 **최대 12개 보관·확인 상태의 최신 8개까지 읽기**이고, 답변 규칙은 별도예요. 문의 담당 교사와 알림장 작성자가 같을 때 같은 말투 조회 대상을 공유해요. 알림장 수정은 편집·확인 이력으로 남아요. 근거 ①·②와 아래 ‘연결을 확인한 범위’에 대응해요. `apps/api/app/core/constants.py:83-85` · `apps/api/app/modules/memories/memories.py:40-62` · `apps/api/app/modules/requests/graph_agent.py:48-61,117-126` · `apps/api/app/modules/daily_notes/runner.py:123-138`

```mermaid
flowchart TD
    Q["보호자 문의 답변 초안"] -->|교사가 고쳐 승인| S["수정 전·후 답변 비교<br/>문체 지침 추출 시도<br/>추출 모델 설정이 있을 때"]
    S -->|추출·저장 성공| M["기관·교사별 말투 지침<br/>최대 12개 보관<br/>확인 상태 최신 8개 읽기"]
    S -->|미설정 또는 실패| O["말투 신규 저장 없음<br/>완료된 문의 승인은 유지"]
    M -->|다음 문의 때<br/>담당 교사 기준 참고| Q
    M -->|다음 알림장 때<br/>입력 작성자 기준 참고| N["아이별 알림장 초안"]
    R["교사가 켠 답변 규칙<br/>알림장 입력 연결 없음"] -->|문의 답변 작성에 참고| Q
    N -->|교사가 본문 수정 저장<br/>또는 확인| E["알림장 편집·확인 이력<br/>말투 추출 연결 없음"]
```

## 근거

- **자료 범위와 가정** · 기준 커밋 `ad2958df`의 **코드 동작을 정리한 사실 자료이며, 실제 사용 검증은 아니에요.** 표의 ‘AI 초안 생성 후 동작’은 코드에 근거하고, ‘기존 교사 업무’와 ‘줄거나 늘어날 수 있는 작업’은 현장 비교를 위한 가정이에요. 실제 교사의 수정 시간·부담 증감은 이 자료에서 측정하지 않았어요. 교사 선호와 문의 규칙의 알림장 적용을 기대하는지 여부는 현장 미확인이며, 실제 반복 수정 횟수도 미측정이에요. 아래 수정량·시간 행의 기록 범위와 한계를 함께 봐요. `apps/api/app/modules/daily_notes/notes.py:402-523` · `apps/api/app/modules/daily_notes/events.py:10-34` · `apps/api/app/modules/daily_notes/runner.py:123-138,449-467`
- **현장 자료의 범위** · 업무 계획에는 **2026-11-20 교사 1명 인터뷰 기록**이 있고, 외부 자료 목록에는 실제 알림장 문체 예시를 받기로 적혀 있어요. 이 기록으로 수정 시간이나 양식 선호를 확정할 수 없어요. 업무 계획의 인터뷰 담당은 기획·평가의 지혜, 지원은 영민이에요. 이 담당 기록은 아래 현장 비교의 담당 배정을 뜻하지 않아요. `Docs/Step1/WBS.md:194` · `data/external/README.md:20-24`
- **① 말투 12개·8개의 단위** · 문체 지침 항목 수예요. 같은 기관·교사의 삭제되지 않은 말투 항목(`memories.kind='tone'`)을 최신순으로 12개까지 유지하며, 초과분은 삭제 시각을 기록하는 논리 삭제로 제외해요. 조회 함수(`load_tones`)는 삭제되지 않고 확인 상태(`confirm_status`)가 `confirmed`인 최신 8개까지 읽어요. 이 컬럼의 기본값이 `confirmed`이므로, 조회 조건만으로 교사가 말투마다 따로 승인했다고 해석하지 않아요. `apps/api/app/core/constants.py:83-85` · `apps/api/app/modules/memories/memories.py:40-62` · `apps/api/migrations/versions/0017_child_memories.py:12` · [결정 근거 기억-1: 말투 보관·조회 개수](../결정_근거.md)
- **② 말투·규칙 그림의 화살표** · 문의 승인 후 처리에 **덮어쓰기 전 답변 초안과 교사 수정문**을 넘겨요. 교사의 수정 승인(`edit_approve`)이고 추출 모델 설정(`LLM_MODEL_MEMORY`)이 있을 때 말투 추출을 시도해요. 미설정은 추출을 건너뛰고, 실패는 오류 이력을 남겨요. 이미 끝난 승인을 되돌리는 처리는 없어요. 말투는 어미·호칭·이모티콘·문장 길이·문장 나누기의 참고 지침이에요. `apps/api/app/modules/cards/cards.py:320-353,423-428` · `apps/api/app/modules/memories/memories.py:65-102` · `agents/prompts/memory.md:17-19` · `agents/prompts/documents.md:92`
- **② 문의·알림장 입력과 규칙** · 문의 답변을 만드는 두 경로는 모두 말투·켜진 답변 규칙을 조회해요. 규칙은 교사가 초안을 거절·종결하며 남긴 이유를 모아 제안하고, 교사가 켠 것만 읽어요. 알림장 생성 입력의 말투와 문의용 답변 규칙은 구분해요. `apps/api/app/modules/documents/answer.py:118-140` · `apps/api/app/modules/requests/graph_agent.py:114-126` · `apps/api/app/modules/cards/cards.py:336-339` · `apps/api/app/modules/memories/memories.py:251-258,299-337` · `apps/api/app/modules/daily_notes/runner.py:123-138` · `agents/graphs/daily_note.py:318-334` · [결정 근거 기억-13: 켜진 답변 규칙 개수](../결정_근거.md)
- **③ 아이별 그림의 저장·검토·재수정·확인** · 초안 최초 저장은 지적이 있으면 확인 필요(`needs_check`), 없으면 초안(`draft`) 상태예요. 발송 전 본문 수정 저장은 이전 교사 확인을 해제해요. 서버는 미해결 지적이 있으면 확인 요청을 거부하고, 모두 해결한 뒤 확인하면 발송 준비(`ready`)로 기록해요. 확인만으로 발송되지는 않아요. `apps/api/app/modules/daily_notes/review.py:139-151` · `apps/web/src/features/notes/NoteDetail.tsx:89-96,111-173,182-203,310-354,403-412` · `apps/api/app/modules/daily_notes/notes.py:410-437`
- **④ 묶음 확인과 반 발송 그림의 발송·차단·재생성** · 묶음 확인은 지적 없는 초안에 아이별 확인 요청을 반복해요. 별도 미리보기의 버튼은 인원수를 붙인 ‘N명에게 보내기’예요. 서버는 반 생성 작업의 성공과 아이별 글 존재를 검사하고, 이미 발송된 글을 제외한 대상의 확인·미해결·본문 구조를 검사해요. 준비 미완료는 충돌 오류(`409 NOTE_BATCH_BLOCKED`), 본문 구조 오류는 입력 오류(`422`)예요. 발송 상태와 활성 보호자용 알림을 등록하며 기기 수신까지 확인한 것은 아니에요. 기기 수신 확인은 두 그림의 범위 밖이에요. `apps/web/src/features/notes/NotesPage.tsx:520-554,567-589,780-842` · `apps/api/app/modules/daily_notes/notes.py:440-453,481-509` · `apps/api/app/core/note_content.py:8-12` · `apps/api/app/api/schemas/actions.py:149-190` · [결정 근거 검수·안전-3: 최종 실행 권한](../결정_근거.md)
- **④ 차단 뒤 교사가 선택하는 경로** · 작성 실패 화면에는 같은 입력으로 다시 만들기 버튼이 있고, 반 목록에서도 다시 만들기를 요청할 수 있어요. 발송한 글이 하나라도 있으면 서버가 재생성을 막아요. 재생성은 교사 수정본·확인된 글을 보호하므로, 실패·누락이 무조건 복구된다는 뜻은 아니에요. `apps/web/src/features/notes/NotesPage.tsx:391-397,504-516,846-852` · `apps/api/app/modules/daily_notes/notes.py:294-330` · `apps/api/app/modules/daily_notes/runner.py:337-341,434-438`

<details><summary>연결을 확인한 범위·알림장 항목 순서·수정량과 시간의 한계</summary>

**연결을 확인한 범위** · 기준 커밋의 `apps/api/app`·`agents`에서 말투 조회·추출·저장 호출을 검색하고, 알림장 입력 구성·발송 전 수정·발송 후 정정·확인·발송 경로를 대조했어요. 알림장 편집 이력은 초안을 다시 만들 때 교사 수정본을 보존하는 데 쓰여요. 문의의 말투 추출과 달리 알림장의 수정·확인·발송에서 추출을 부르는 연결은 찾지 못했어요. 알림장 이력에서 말투 저장소로 향하는 연결은 확인한 코드에 없어요. `apps/api/app/modules/daily_notes/notes.py:402-523` · `apps/api/app/modules/daily_notes/events.py:10-26` · `apps/api/app/modules/daily_notes/runner.py:123-138,337-341` · `apps/api/app/modules/memories/memories.py:74-102`

| 확인할 것 | 확인한 사실과 한계 | 근거 |
|---|---|---|
| 생성 순서·저장 순서·화면 | 생성은 조건에 맞게 만들어진 ‘오늘 하루 → 아이별 내용·보호자 요청 → 준비물 → 식사’ 줄을 합쳐요. 투약·귀가는 이 가운데 보호자 요청 줄이며, 보호자 요청의 구조화 입력·교사 완료 기록으로 코드가 조립해요. 여러 업무 담당 AI가 함께 처리하며 담당 반 권한을 대조하는 저장 경로는 준비물을 빼고, 공개 대상 문서에서 안내 원문·행사 날짜를 대조한 반 공통 준비물이 있으면 맨 뒤에 붙여요. 교사 화면은 저장된 순서를 표시해요. | 생성·투약·귀가: `agents/graphs/daily_note.py:166-176,282-315,539-544` / 입력: `apps/api/app/modules/daily_notes/runner.py:117-138` / 저장: `apps/api/app/modules/daily_notes/runner.py:327-334,432,454-467` · `apps/api/app/modules/daily_notes/review.py:108-130` / 표시: `apps/web/src/features/notes/NoteDetail.tsx:318-325` |
| 메모와 말투의 범위 | ‘반 활동’과 ‘아이별 메모’는 별도 입력이고, ‘아이 돌봄 메모’는 보호자가 확인한 기억 정보라 알림장 AI에 보내지 않아요. 아이별 메모에는 관찰 기록도 합쳐요. AI 작성 프롬프트는 메모를 문장화하되 없는 감정·평가·약속을 더하지 않도록 정해요. 지침의 존재가 준수 실측을 뜻하지는 않아요. 투약·귀가 완료 업무의 범위는 [유치원 업무 조사](../시스템_설명/유치원_업무_조사.md)와 함께 봐요. | 입력: `apps/api/app/modules/daily_notes/runner.py:123-138` / AI 지침: `agents/prompts/documents.md:56-59,83-92` / 별도 돌봄 줄: `agents/graphs/daily_note.py:282-315` |
| 수정량 | AI 원본(`ai_original`)을 남긴 뒤 서버가 생성 중 바뀐 보호자 요청·준비물을 맞출 수 있어요. 보낼 때 두 글의 편집 거리·수정률·그대로 보냈는지를 남기고, 원장은 주·기능·반·교사별로 모아 봐요(#566). 서버가 다시 넣은 준비물은 문구가 그대로면 수정으로 세지 않아요(#614). 그 밖에 서버가 맞춘 보호자 요청 줄은 섞일 수 있어요. | `apps/api/app/modules/daily_notes/runner.py:481-502` · `apps/api/app/modules/daily_notes/notes.py:423-439` · `apps/api/app/api/routes/insights.py:18` · `apps/api/app/modules/daily_notes/audit.py:126-135` · [결정 근거 알림장-11](../결정_근거.md) |
| 시간 | 편집·확인 이력과 확인·발송 시각은 남아요. 확인한 상세 화면·저장 경로에는 열람·입력 시작과 끝을 작업 시간으로 기록하는 연결이 없어요. 이력 간격에는 대기·중단 시간이 섞일 수 있어 교사의 실제 수정 시간으로 확정할 수 없어요. | 상세 화면: `apps/web/src/features/notes/NoteDetail.tsx:89-96,111-203,318-354` / 이력·시각: `apps/api/app/modules/daily_notes/events.py:19-34` · `apps/api/app/modules/daily_notes/notes.py:420-436,505-509` |

</details>

[^확인]: 저장·확인·발송: `apps/api/app/modules/daily_notes/review.py:139-151` · `apps/api/app/modules/daily_notes/notes.py:415-437,481-509` · `apps/web/src/features/notes/NoteDetail.tsx:182-203,310-354` · `apps/web/src/features/notes/NotesPage.tsx:536-554,804-842`. 단계 대응은 [검수·승인 흐름](../시스템_설명/검수_승인_흐름.md)의 ①~⑦ 분류를 따랐어요.

## 팀이 정할 것

아래는 미결 항목이에요. 우선순위·담당 배정·도입 방식·효과는 이 자료에서 정하지 않아요. 괄호의 근거는 질문이 생기는 현재 동작·자료를 가리켜요.

- **비교 조건과 담당** · 시범 교사의 빈 양식과 기존 작성 방식 범위를 어디까지 받을까요? 기존 방식과 AI 방식에 똑같이 넣을 가상 반 활동·아이별 메모를 누가 준비하고 비교할까요? 기획·평가와 지원 역할 중 이번 현장 비교 담당은 별도로 정해야 해요. (`Docs/Step1/WBS.md:194` · `data/external/README.md:24`)
- **양식과 말투의 적용 범위** · 교사 양식 저장 기능을 둘지, 문의·알림장의 말투를 구분할지, 켜진 답변 규칙을 알림장에도 연결할지 정할까요? 지금 말투 조회는 공유하지만 알림장 생성 입력에 답변 규칙은 없어요. (`apps/api/app/modules/requests/graph_agent.py:117-126` · `apps/api/app/modules/daily_notes/runner.py:123-138`)
- **알림장 수정의 기억 연결** · 이번 알림장만 고치는 일과 앞으로의 초안에도 쓸 말투 지침으로 저장하는 일을 어떻게 구분할까요? 알림장 수정에도 말투 추출을 연결할지 정해야 해요. (`apps/api/app/modules/daily_notes/notes.py:402-523` · `apps/api/app/modules/cards/cards.py:423-428`)
- **측정의 시작·끝과 분리 기준** · 처음 보는 초안부터 최종 저장·확인·발송 중 어디까지 잴까요? 대기·중단 시간과 서버 자동 변경을 어떻게 분리하고 양식·말투·사실별 수정 횟수를 기록할까요? 현장 비교 담당과 개발 담당도 정해야 해요. (`apps/api/app/modules/daily_notes/runner.py:449-467` · `apps/api/app/modules/daily_notes/events.py:19-26` · [결정 근거 알림장-11: 수정량 집계 과제](../결정_근거.md))
