# 보호자(학부모)에게 AI 알림장 초안을 보여 줄 때의 결정 자료

**지금 보호자는 교사가 발송한 알림장만 읽어요. 교사 확인 전 원본 전체 선공개는 별도 조회 권한·API 응답·화면·공개 이력 구현이 필요한 검토 대상이에요.** 현재 조회·응답은 근거 ④·⑤에 있어요.

```mermaid
flowchart TD
    A["글 작성·검사"] --> B["교사 수정·확인"] --> C["교사가 반 보내기"]
    C --> D["연결된 아이 보호자 홈<br/>발송한 최종본 표시"]
    A -.->|원본 전체 선공개·미구현| E["보호자 원본 열람<br/>별도 권한·API·화면·공개 이력 필요"]
```

실선은 현재 발송·열람 흐름, 점선은 교사 확인 전 원본 전체 선공개의 미구현 가정이에요. 원본은 최신 요청 반영 전 본문이에요. 현재 흐름은 근거 ①~④, 선공개 가정은 근거 ⑤에 연결돼요.

## 읽을 기준과 용어

| 용어·전제 | 뜻과 현재 범위 | 근거 |
|---|---|---|
| 원본 전체(`ai_original`) | 생성 결과 본문 JSON의 모든 항목이에요. 가능한 항목은 오늘 활동(`day`), 아이 이야기(`child`), 투약·귀가·문의(`medication`·`pickup`·`inquiry`), 준비물(`supplies`), 식단(`meal`)이에요. 입력에 따라 일부만 있어요. 모델 문장과 코드가 조립한 반 공통·투약·귀가 문구를 포함해요. **불변의 최초 생성 이력은 아니에요.** 편집 전 재생성 때 갱신할 수 있고, 과거 데이터에는 당시 본문을 복사해 채운 이력도 있어요. | 구성: `agents/graphs/daily_note.py:196-211,282-314,539-544` · 항목: `apps/api/app/api/schemas/actions.py:167-183` · 갱신: `apps/api/app/modules/daily_notes/review.py:144-147` · 과거 복사: `apps/api/migrations/versions/0003_daily_note_history.py:22-25` |
| 현재 본문(`content`) | 원본 복사 뒤, 생성 중 접수·수정·취소된 보호자 요청과 준비물 규칙을 맞춰 저장하는 본문이에요. 이후 교사가 편집해요. 그 최신화 단계는 **현재 본문만** 바꾸며 원본에 거꾸로 반영하지 않아요. | `apps/api/app/modules/daily_notes/runner.py:449-480` · `apps/api/app/core/care.py:42-69` · 교사 편집: `apps/api/app/modules/daily_notes/notes.py:410-428` |
| 교사 확인 항목(`open_checks`) | 모델 검사와 규칙 코드가 남긴 목록이에요. 대상 항목(`item_key`), 종류(`kind`), 문제(`problem`), 할 일(`action`), 해당 문장(`sentence`), 요청 ID가 있어요. 해결 처리 뒤 남은 것을 **미해결 확인 항목**으로 불러요. | 모델·규칙: `agents/graphs/daily_note.py:226-257,376-406,487-508` · 스키마: `apps/api/app/api/schemas/views.py:336-344` · 해결 처리: `apps/api/app/modules/daily_notes/notes.py:415-428` |
| 이 문서의 비교 범위 | ‘원본 전체 선공개’는 위 원본의 본문 전체를 뜻해요. 현재 본문 공개나 항목 요약·제외는 다른 범위예요. 아래 비교는 영향 분석용 가정이며 합의된 기능 목록이 아니에요. | 문서 기준 · 원본/현재 본문 분기: `apps/api/app/modules/daily_notes/runner.py:449-480` |

## 현재 동작과 원본 선공개의 이점·위험

| 볼 점 | 지금 코드의 보호 장치·동작 | 원본 전체를 먼저 공개할 때의 차이 | 근거 |
|---|---|---|---|
| 더 이른 열람·오류 제보 기회 | 반 생성 성공·누락 없음·미발송 글의 교사 확인을 거친 뒤 발송해요. 보호자 답장은 발송된 알림장을 출처로 새 문의를 접수해요. | 발송 대기 중 원본을 읽는 경로가 생기는 가정이에요. 기존 답장을 초안 제보에 바로 쓰려면 새 조회 권한과의 관계를 다뤄야 해요. | 발송: `apps/api/app/modules/daily_notes/notes.py:481-509` · 답장: `apps/api/app/modules/daily_notes/notes.py:65-72`와 `apps/api/app/core/scope.py:127-138` · 근거 ⑧ ‘검증 범위와 측정 한계’ |
| 투약·귀가가 완료된 것처럼 보이는 위험(허위 완료) | 투약·귀가 요청은 모델 작성 입력에서 빼고 요청·완료 기록으로 조립해요. 취소·거절되지 않은 투약은 완료 전·후 모두 교사 확인 항목을 붙여요. **투약 미완료 자체는 발송 금지가 아니에요.** | 교사의 문장 확인 전에 원본이 노출돼요. 원본 복사 뒤 갱신한 요청 내용은 원본에 반영되지 않아요. 기록 조립만으로 모든 본문의 사실 정확성이 보장되지는 않아요. | 작성 입력·조립·확인: `agents/graphs/daily_note.py:276-314,376-406` · 완료 문구·동기화: `apps/api/app/core/care.py:20-30,42-69` · 미완료 안내: `apps/api/app/modules/daily_notes/notes.py:368-375` · 발송 조건: `apps/api/app/modules/daily_notes/notes.py:481-509` · 원본 복사: `apps/api/app/modules/daily_notes/runner.py:449-453` |
| 민감 정보·다른 아이 | 작성 입력의 활동·준비물·식단·아이 메모·돌봄 외 요청 글·기억·돌봄 메모에 휴대전화·주민번호·계좌번호 형식·이메일 마스킹을 적용해요. 다른 아이 이름은 규칙 코드가 확인 항목으로 남겨요. | **입력 마스킹은 보호자 공개용 출력 필터가 아니에요.** 같은 작성 함수에서 아이 이름·반 이름·조회 결과(`found`)는 위 마스킹 호출을 거치지 않아요. 투약 수치·귀가 귀가 동행자 이름을 조립한 줄도 있어 원본 전체 공개 시 그 내용이 포함될 수 있어요. | 마스킹 형식: `agents/guardrails/sensitive.py:5-22,32-40` · 적용 범위: `agents/graphs/daily_note.py:271-279,318-334` · 투약·귀가 동행자 조립: `agents/graphs/daily_note.py:291-314` · 다른 아이: `agents/graphs/daily_note.py:376-405` · 교사 처리: `apps/api/app/modules/daily_notes/notes.py:415-428` |
| 교사 확인 전 노출 | 보호자용 알림장 목록과 개별 조회는 같은 기관·연결된 아이의 발송 완료(`sent`) 글로 제한해요. 아이별 확인(`ready`)만으로는 발송되지 않아요. | 선공개는 기존 **발송 완료 상태만 조회**하는 경계보다 먼저 읽게 하는 기능이에요. 기관·아이 연결 제한은 별도 조회에서도 다뤄야 해요. 현재 ‘발송·공개·예약·확정은 사람 전용’ 원칙과의 관계는 맨 아래 결정 질문이에요. | 조회: `apps/api/app/modules/daily_notes/notes.py:334-365` · `apps/api/app/core/scope.py:49-53,127-138` · 확인/발송: `apps/api/app/modules/daily_notes/notes.py:415-428,481-509` · [결정 근거: 검수·안전-3 — 사람 전용 최종 실행(H8)](../결정_근거.md) |
| 정정·재생성·공개 종료 | 교사·원장이 발송본을 정정하고, 해당 아이와 연결된 보호자 계정 중 활성 계정(`role=parent`, `is_active=true`)에 정정 알림을 등록해요. 재생성 저장 때 편집·확인·발송 글은 보존해요. | 초안 공개 종료, 누가 어떤 버전을 읽었는지 기록, 내용 변경 때 그 열람자에게 안내하는 기능은 별도예요. **비공개 전환은 이후 조회를 막는 개념이며 이미 열람한 내용을 회수하는 기능은 아니에요.** | 정정 권한: `apps/api/app/api/routes/resources.py:110-114` · 정정·알림: `apps/api/app/modules/daily_notes/notes.py:440-478` · 보존: `apps/api/app/modules/daily_notes/runner.py:432-450`와 `apps/api/app/modules/daily_notes/review.py:144-147` · 미구현 범위: 근거 ⑤ · 마지막 문장은 공개 종료의 범위 정의예요. |

## 공개 범위별 영향 비교

| 비교를 위한 가정 | 현재와 달라지는 일 | 사실 근거와 구현 참고 위치 |
|---|---|---|
| 발송본만 유지 | 공개 기능 자체의 새 변경은 0줄이에요. ‘AI 작성 도움·교사 확인’ 표시를 추가한다면 별도 화면 변경이에요. 원본 컬럼의 존재만으로 AI 작성 여부를 판정할 수는 없어요. | **사실 근거**: 과거 현재 본문 복사 `apps/api/migrations/versions/0003_daily_note_history.py:22-25` · **표시 추가 시 참고**: `apps/api/app/api/schemas/views.py:378-391` · `apps/web/src/features/parent/ParentHome.tsx:90-110` |
| 교사가 반 활동 한 줄을 먼저 공개 | 영향 비교용 가정이며 현재 별도 선공개 기능은 없어요. 아이별 원본 공개와 달리 문장 선택·공개 동작·공개 상태 저장을 설계하는 경우예요. | **현재 범위**: 발송본 조회·권한인 근거 ④·⑤, 필수 동의 구조 `apps/api/app/core/consents.py:8-39` · **구현 참고**: 반 발송 화면 `apps/web/src/features/notes/NotesPage.tsx:804-842`, 반 권한 `apps/api/app/core/scope.py:35-53` · [결정 근거: 개인정보·동의-3 — 가입 시 필수 항목](../결정_근거.md) |
| 교사 확인 전 원본 전체 공개 | 아래 상세 표의 가정이에요. 요약·민감 항목 제외를 택하면 원본 전체 공개와 다른 명세예요. 그 경우 어떤 가공·출력 검증이 필요한지도 새로 정하는 범위예요. | **사실 근거**: 원본/현재 본문 분기 `apps/api/app/modules/daily_notes/runner.py:449-480`, 현재 출력 `apps/api/app/modules/daily_notes/notes.py:276-291` · **미구현 범위**: 근거 ⑤ |

<details><summary>현재 작성·검토·발송의 상세 흐름과 미구현 원본 선공개 가정</summary>

공개 여부를 정하기 위한 사실 자료예요. 그림은 글 작성부터 보호자 열람까지를 보여 줘요. **실선은 현재 구현**, **점선은 원본 전체 선공개를 가정한 미구현 경로**예요. 원본은 최신 요청 반영 전 본문, 확인 항목은 교사가 처리할 목록이에요. 자세한 뜻과 한계는 위 용어 표에 있어요.

```mermaid
flowchart TD
    subgraph CHILD["아이별 작성·교사 확인"]
        A["모델·코드로 글 작성·검사<br/>아이별 오류면 대체 글·확인 항목"]
        B["생성 결과 원본 보관<br/>최신 요청 반영 전 본문"]
        C["최신 보호자 요청·준비물 반영<br/>현재 본문 저장"]
        D["교사가 본문 수정<br/>확인 항목 처리"]
        N["확인 없이 저장<br/>미확정 또는 확인 필요"]
        E["교사 확인 완료<br/>아이별 발송 준비"]
        A -->|아이별 결과 저장| B --> C --> D
        D -->|미해결 항목 없이 확인| E
        D -->|확인 없이 저장| N -->|계속 처리| D
    end
    subgraph BATCH["반 일괄 발송·반 전체 검사"]
        F{"생성 성공·누락 없음?<br/>미발송 글 모두 확인·미해결 없음?<br/>본문 구조 유효?"}
        G["반 발송 차단<br/>생성 작업·아이별 글 재확인"]
        X["반 생성 작업 실패 표시"]
        R["교사가 같은 입력 ID로 재생성<br/>발송본 있는 묶음은 재생성 거절"]
        H["반 발송 완료 처리<br/>보호자 알림 등록"]
        F -->|아니요| G
        F -->|예| H
        X -->|발송 요청 때 차단| G
    end
    E -->|교사가 반 보내기 요청<br/>다른 아이의 미확인도 검사| F
    A -->|반 작업 예외 발생| X
    G -->|미확인·미해결·본문 구조 오류 수정| D
    G -->|생성 실패·누락이면 재생성 선택| R
    R -->|저장 때 편집·확인본 보존| A
    H --> I["아이와 연결된 보호자 홈에<br/>발송한 최종본 표시"]
```

다음 그림은 **교사 확인 전 원본 전체 선공개를 택할 때의 미구현 경로**예요. 공개 주체·시점·종료 조건은 미정이고, 종료 후 최종본 표시는 발송본이 있을 때만 가능한 가정이에요. 현재 본문 공개를 택하면 출발 데이터도 달라져요. 근거 ⑤와 말미 결정 질문에 연결돼요.

```mermaid
flowchart TD
    O["최신 요청 반영 전 원본"] -.->|공개 주체·시점 미정| J["새 선공개 API가 권한·공개 상태 검사<br/>전용 응답 반환"]
    J -.-> K["보호자 홈에 원본 전체 표시<br/>교사 확인 전임을 구분"]
    K -.->|종료 시점·조건 미정| L["초안 공개 종료"]
    S["교사가 발송한 최종본"] -.->|발송과 초안 종료 연동 필요| L
    L -.->|발송본이 있을 때만| I["보호자 홈의 최종본으로 전환"]
```

</details>

<details><summary>개발 영향 상세: 비교용 줄 수 산식·함수·DB 마이그레이션</summary>

### 원본 전체 공개를 가정한 변경 위치와 크기

아래는 **코드 길이와 비교 블록 수로 계산한 규모 시나리오**예요. 인용 구간의 시작~끝 줄을 빈 줄·주석 포함해 센 길이에 표의 블록 수를 곱했어요. 블록 수는 공개·종료·조회 등 책임을 나눠 보는 분석 가정이며, 신규 구현 줄 수의 검증값·견적·작업 시간은 아니에요. 여러 행이 같은 파일을 건드려 합계는 내지 않아요. 최종 저장 구조·응답 필드는 맨 아래 결정 질문이에요.

| 바꿀 파일·기존 함수/구성요소 | 추가할 책임과 대략 규모 산식 | DB 마이그레이션 | 기준 코드·역할 |
|---|---|---|---|
| 서버 조회·권한 | `daily_notes/notes.py`의 `view`·`list_notes` 참고 원본 전용 조회·필요한 필드만 반환하는 로직: **48줄×1~2블록=약 48~96줄**. `scope.py`의 `note_in_scope` 참고 기관·아이 연결·공개 상태 검사: **12줄×2~4블록=약 24~48줄**이에요. | 조회 로직만으로는 불필요해요. 공개 상태 저장 변경은 아래 ‘공개 버전 보관·재생성·정정 안내’ 행이에요. | 조회/응답 16줄+32줄: `apps/api/app/modules/daily_notes/notes.py:276-291,334-365` · 현재 권한 12줄: `apps/api/app/core/scope.py:127-138` |
| API·응답 계약 | `resources.py`의 기존 알림장 라우트 묶음 참고 조회·공개·종료 계약: **22줄×1~3블록=약 22~66줄**. `views.py`의 `NoteView` 참고 전용 응답: **14줄×1~2블록=약 14~28줄**이에요. 현재 응답의 확인 항목·사진·답장과 본문 `source` 안의 문서/요청/사진 ID를 새 응답에 포함할지는 별도예요. | API 계약만 바꾸면 불필요해요. | 라우트 22줄: `apps/api/app/api/routes/resources.py:99-120` · 응답 14줄: `apps/api/app/api/schemas/views.py:378-391` · 출처 ID 구조: `apps/api/app/api/schemas/actions.py:149-164` |
| 보호자 화면·웹 타입 | `ParentHome.tsx`의 현재 알림장 표시 영역 참고 선공개 표시·미확인 구분·최종본 전환: **52줄×1~3블록=약 52~156줄**. `api/notes.ts`의 조회 훅 참고 새 조회·종료 연동: **8줄×3~5블록=약 24~40줄**. `domain/notes.ts`의 `DailyNote` 참고 새 타입: **19줄×1~2블록=약 19~38줄**이에요. | 웹 변경만으로는 불필요해요. | 표시 52줄: `apps/web/src/features/parent/ParentHome.tsx:76-127` · 조회 8줄: `apps/web/src/api/notes.ts:19-26` · 타입 19줄: `apps/web/src/domain/notes.ts:64-82` |
| 공개 버전 보관·재생성·정정 안내 | `notes.py`의 `correct`·`_notify_guardians` 참고 공개·종료·열람 버전·변경 안내: **39줄×2~4블록=약 78~156줄**. `review.py`의 `save_note`와 `runner.py` 저장 구간을 참고한 재생성 처리: **22줄×2~3블록=약 44~66줄**. `events.py`의 `record` 참고 공개·종료·열람 이벤트: **8줄×3블록=약 24줄**이에요. | 공개 버전(스냅샷)·대상·종료·열람을 새 컬럼/테이블로 저장하면 **필요**해요. 기존 동의 테이블 생성 함수 길이 15줄×3~5블록=**약 45~75줄**을 놓은 가정이에요. 실제 스키마에 따라 달라져요. | 정정·활성 보호자 알림 39줄: `apps/api/app/modules/daily_notes/notes.py:440-478` · 저장 22줄·원본 덮어쓰기: `apps/api/app/modules/daily_notes/review.py:133-154` · 호출 지점: `apps/api/app/modules/daily_notes/runner.py:432-480` · 기록 8줄: `apps/api/app/modules/daily_notes/events.py:19-26` · 원본 단일 컬럼: `apps/api/migrations/versions/0003_daily_note_history.py:22-30` · 테이블 생성 비교 15줄: `apps/api/migrations/versions/0016_user_consents.py:21-35` |
| 보호자별·아이별 초안 공개 수신 설정(켜기/끄기)을 두는 경우 | `core/consents.py`의 `required_items`·`view`와 동의 저장 모듈에 설정 조회·저장·조회 차단 연동을 추가하는 가정이에요. 기존 `agree` 11줄×3~5블록=**약 33~55줄**, `ConsentsPage`의 내역 표시 25줄×1~2블록=**약 25~50줄**을 비교해요. | 아이별 선택·해제 시각을 저장하면 **필요**해요. 기존 `user_consents`는 기관·사용자·동의 항목·약관 버전 단위이며 아이 컬럼이 없어요. 같은 생성 함수 15줄×2~3블록=**약 30~45줄**을 비교해요. | 필수 항목 구조: `apps/api/app/core/consents.py:8-39` · 저장 11줄: `apps/api/app/modules/consents/consents.py:36-46` · 생성 구조/15줄: `apps/api/migrations/versions/0016_user_consents.py:21-35` · 화면 25줄: `apps/web/src/features/consent/ConsentsPage.tsx:11-35` · [결정 근거: 개인정보·동의-3 — 기존 가입 필수 항목의 근거](../결정_근거.md) |
| 통합 테스트·Mock 구현 | `test_batch_atomic_patch_and_parent_visibility`·`test_scope_and_roles_on_all_note_operations`의 인용 구간 **32줄+13줄=45줄×3~5블록=약 135~225줄**을 선공개·다른 아이 차단·종료·재생성·권한 유지 비교 단위로 삼아요. Mock 백엔드의 목록·권한도 새 계약에 맞추는 범위예요. Mock은 설정에 따라 선택되는 대체 백엔드이며 특정 용도 전용으로 단정하지 않아요. | 테스트와 Mock 구현 변경 자체에는 마이그레이션이 불필요해요. | 테스트 인용 구간: `tests/integration/api/test_daily_notes.py:688-719,809-821` · Mock 선택: `apps/api/app/backend.py:1-21` · Mock 조회/권한: `apps/api/app/mock/notes.py:46-52,370-375` |

</details>

## 근거

코드는 커밋 **`ad2958df`**의 고정 본문을 기준으로 읽었어요. 인용한 기존 통합 테스트는 실행하지 않았고, 새 기능 효과의 실측값도 제공하지 않아요. 아래 번호는 그림 구간과 표의 상세 근거예요.

① **작성·대체 결과 → 원본 → 현재 본문**: 모델·코드로 글을 만들고 아이별 결과 누락·형식·출처 오류는 대체 글로 바꿔 저장할 수 있어요. 반 실행 예외는 별도로 생성 실패 상태를 남겨요. 모든 실패가 저장 없이 끝나는 흐름은 아니에요. 원본은 최신화 직전 본문이며, 준비물 재구성과 관찰 변경에 따른 대체도 있어 순수 모델 출력 전체로 볼 수 없어요. `agents/graphs/daily_note.py:196-257,539-544` · `apps/api/app/modules/daily_notes/runner.py:148-192,405-424,432-480`

② **교사 처리 → 아이별 확인**: 미해결 확인 항목이 남으면 확인 요청을 거절해요. 확인하면 `ready`, 확인 없이 저장하면 미해결 여부에 따라 `needs_check` 또는 `draft`예요. 화면의 일괄 확인도 아이별 PATCH 요청을 순서대로 보내요. `apps/api/app/modules/daily_notes/notes.py:402-437` · `apps/web/src/features/notes/NoteDetail.tsx:182-203,403-412` · `apps/web/src/features/notes/NotesPage.tsx:536-554`

③ **반 보내기 → 차단·복구·발송**: 반 보내기는 교사 권한이며 서버가 생성 작업 성공·글 누락·미확인·미해결·본문 구조를 검사해요. 구조 검사는 항목 1개 이상, 정해진 항목 종류, 비어 있지 않은 이름표/값, 출처 유형별 필드를 검사해요. 사실 정확성 검사는 아니에요. 교사 수정 API도 같은 검사를 사용하므로 유효한 본문으로 저장·확인 후 재요청하는 경로가 있어요. 화면 오류 안내가 본문 구조 문제를 정확히 짚어 주는 기능까지 있다고 보지는 않아요. 재생성 거절 조건은 **같은 입력 ID의 발송본 존재**이며 저장 때 편집·확인·발송본을 보존해요. `apps/api/app/api/routes/resources.py:105-120` · `apps/api/app/modules/daily_notes/notes.py:294-330,402-428,481-509` · `apps/api/app/core/note_content.py:8-12` · `apps/api/app/api/schemas/actions.py:149-183` · `apps/api/app/modules/daily_notes/runner.py:432-450` · `apps/web/src/features/notes/NotesPage.tsx:568-589` · [결정 근거: 알림장-8 — 반 일괄 발송](../결정_근거.md)

④ **발송 → 보호자 홈**: 서버가 기관·아이 연결·발송 상태를 검사하고 홈은 선택한 아이의 알림장을 골라 표시해요. 교사용 알림장 상세 화면의 ‘보호자에게 이렇게 보여요’ 영역은 교사 확인용 미리보기예요. 보호자 초안 선공개 기능과는 구분해요. `apps/api/app/modules/daily_notes/notes.py:334-365` · `apps/api/app/core/scope.py:49-53,127-138` · `apps/web/src/features/parent/ParentHome.tsx:31-49,76-127` · `apps/web/src/features/notes/NoteDetail.tsx:310-318`

⑤ **점선은 새 기능의 가정**: 인용한 알림장 응답·라우트·기록 함수·보호자 홈에서 원본 선공개/종료/열람 버전 기능을 찾지 못했어요. 응답에는 원본·공개 종료 시각·열람 이력이 없고 기존 정정은 `sent`만 받아요. 공개 주체·시점·종료 조건을 정한 사실은 이 자료에 없어요. 점선의 원본 기준은 영향 분석 가정이며 현재 본문을 고르면 다른 범위예요. `apps/api/app/modules/daily_notes/notes.py:276-291,456-478` · `apps/api/app/api/schemas/views.py:378-401` · `apps/api/app/api/routes/resources.py:99-120` · `apps/api/app/modules/daily_notes/events.py:19-26` · `apps/web/src/features/parent/ParentHome.tsx:31-49,76-127`

⑥ **투약·귀가와 교사 확인**: 모델 입력용 요청 목록(`masked_requests`)에서 투약·귀가를 빼고 별도 코드 문구(`care_lines`)로 조립해요. 투약의 약 이름·용량·시각이 모두 있고 누락 표시가 없을 때 미완료이면 ‘아직 투약 완료 표시 전’ 안내를 붙여요. 입력 부족 때는 요청 원문을 쓰므로 이 문구가 모든 줄에 붙지는 않아요. 완료 기록과 결과 문구가 있고 누락 표시가 없을 때 결과를 붙여요. 날짜 관련 확인 항목(`date_check`)·민감 정보·다른 아이 관련 확인 항목은 자동 삭제 보장 대신 교사 처리를 거쳐요. `agents/graphs/daily_note.py:29-38,276-314,376-406,487-508` · `apps/api/app/core/care.py:20-30,42-69` · `apps/api/app/modules/daily_notes/notes.py:415-428` · [결정 근거: 알림장-1(D37) — 투약·귀가 기록 조립, 알림장-3 — 재작성과 교사 판단 구분](../결정_근거.md)

⑦ **검토 확인과 최종 실행 권한**: 여러 업무 결과의 확인·재점검을 다루는 검토함 기능은 알림장 보내기 화면과 별개예요. 허용 동작 목록에는 발송이 없고 버전·담당자를 대조해요. ‘발송·공개·예약·확정은 사람 전용’은 장부 검수·안전-3의 실행 원칙 **H8**이며 그래프의 중단 조건 코드와 별개예요. 알림장-1의 **D37은 같은 장부 행의 병기 식별자**예요. `apps/api/app/modules/orchestration/review_actions.py:52-63,99-107` · `agents/compare/holds.py:1-5` · [검수와 승인 흐름](../시스템_설명/검수_승인_흐름.md) · [결정 근거: 검수·안전-3 — 사람 전용 최종 실행](../결정_근거.md)

⑧ **검증 범위·효과 수치**: 실제 열람 시점 단축·오류 발견·문의 증감 수치는 이 자료에 없어요. 아래는 기존 테스트를 읽은 범위와 새 기능의 검증·측정 한계예요.

### 검증 범위와 측정 한계

| 구분 | 확인한 범위·실시 상태 | 근거 |
|---|---|---|
| 기존 통합 테스트 코드 읽기(미실행) | 발송 전 보호자 조회 0건, 미확인 시 반 발송 차단, 발송 후 연결된 아이만 조회, 보호자의 발송 권한 거부 사례가 정의돼 있어요. **이번 자료는 이 테스트의 현 커밋 통과 결과를 제공하지 않아요.** | `tests/integration/api/test_daily_notes.py:688-719,809-821` |
| 새 기능 권한 테스트 | **못 함(기능 미구현)**이에요. 확인한 기존 코드와 테스트는 새 선공개의 공개/종료·다자녀별 글 분리·보호자와 아이의 연결 해제 후 재조회·재생성·최종본 전환을 검증하지 않아요. `scope._guardian`은 현재 연결 테이블의 존재를 검사하며 연결 해제 기능 자체의 구현 여부는 여기서 판정하지 않아요. | 미구현: 근거 ⑤ · 현재 연결 검사: `apps/api/app/core/scope.py:49-53,127-138` · 재생성: `apps/api/app/modules/daily_notes/runner.py:432-468` · 확인한 테스트: `tests/integration/api/test_daily_notes.py:688-719,809-821` |
| 효과·교사 부담 | **못 잼(이 자료에 효과 실측 없음)**이에요. 인용한 코드·테스트 범위에서는 원본 선공개 열람·제보·교사 추가 시간을 재는 기능을 찾지 못했어요. 편집·확인·정정·발송 이벤트만으로 그 효과를 계산하지 않아요. 코드 밖 운영 지표·설문 자료의 존재 여부는 확인 범위 밖이에요. | 이벤트 구조: `apps/api/app/modules/daily_notes/events.py:19-26` · 기존 동작의 기록: `apps/api/app/modules/daily_notes/notes.py:429-436,474-478,504-509` · 테스트 확인 범위: `tests/integration/api/test_daily_notes.py:688-719,809-821` |

⑨ **반 활동 한 줄 공개의 판단 범위**: 교사 버튼의 존재만으로 새 기능의 권한·수신 설정까지 충족했다고 판정하지 않아요. 현재 발송본 조회·권한은 근거 ④·⑤, 가입 필수 동의 구조는 `apps/api/app/core/consents.py:8-39`, 반 권한은 `apps/api/app/core/scope.py:35-53`에 있어요.

## 팀이 정할 것

먼저 **공개 여부·내용**을 정해요. 새 선공개를 선택할 때 공개 주체·표시·수신 설정·종료·효과 측정 범위를 이어서 정해요. 아래는 결정 질문이며 구현 완료나 정책 합의를 뜻하지 않아요.

| 결정할 항목 | 남아 있는 질문 | 연결 근거 |
|---|---|---|
| 공개 여부·내용 | 발송본만 보여 줄까요, 반 활동 한 줄을 따로 공개할까요, 교사 확인 전 원본 전체를 보여 줄까요? 원본과 최신 요청을 반영한 현재 본문 중 어느 것을 뜻하나요? | 위 ‘공개 범위별 영향 비교’의 세 가정 · `apps/api/app/modules/daily_notes/runner.py:449-480` · [결정 근거: 알림장-1 — 기록 조립, 알림장-8 — 반 일괄 발송](../결정_근거.md) |
| 교사 확인 전 노출·공개 주체 | 사람 전용 최종 실행 원칙을 유지하나요, 예외를 두나요? 공개 주체를 해당 반 교사·원장·자동 중 어디까지 허용하나요? 검토함 확인과 공개 동작을 어떻게 구분하나요? | 근거 ⑦ · 현재 교사 수정/발송·교사/원장 정정 권한: `apps/api/app/api/routes/resources.py:105-120` · 반 교사 범위: `apps/api/app/core/scope.py:35-45` · [결정 근거: 검수·안전-3 — 사람 전용 최종 실행](../결정_근거.md) |
| 표시·열람 대상 | 원본·교사 미확인·생성 시점·최종본과의 차이를 어떻게 표시하나요? 보호자별·아이별 초안 공개 수신 설정(켜기/끄기)을 두나요? 반 활동 한 줄과 아이별 원본의 수신 범위는 같나요? 가입 필수 동의와 새 수신 설정의 관계는 무엇인가요? | 위 ‘공개 범위별 영향 비교’와 상세 수신 설정 행 · `apps/api/app/api/schemas/views.py:378-401` · `apps/api/app/core/consents.py:8-39` · `apps/api/migrations/versions/0016_user_consents.py:21-35` · `apps/web/src/features/consent/ConsentsPage.tsx:11-35,47-51` · [결정 근거: 개인정보·동의-3 — 가입 필수 항목](../결정_근거.md) |
| 허위 완료·민감 정보 | 미해결 확인 항목·투약·건강·다른 아이 문장이 남은 원본도 보여 주나요? 항목을 제외한다면 ‘원본 전체’와 다른 공개 범위를 어디까지 정하나요? | 근거 ⑥ · `agents/guardrails/sensitive.py:5-22` · `agents/graphs/daily_note.py:276-334,376-406` · `apps/api/app/core/care.py:20-30,42-69` · `apps/api/app/modules/daily_notes/notes.py:415-428` |
| 종료·정정·오류 제보 | 언제까지 보여 주고 누가 종료하나요? 재생성·요청 변경·최종 발송 때 최초 원본/재생성본/현재 본문/최종본 중 무엇을 보여 주나요? 이미 읽은 보호자에게 누가 어떤 변경 안내를 하고 오류는 누가 접수하나요? | 근거 ⑤ · 현재 답장·정정·발송: `apps/api/app/modules/daily_notes/notes.py:65-72,440-509` · 요청 최신화: `apps/api/app/modules/daily_notes/runner.py:449-480` · 원본 갱신: `apps/api/app/modules/daily_notes/review.py:144-147` |
| 검증 대상·효과 측정 | 구현 후 권한 테스트와 별도로 보호자 열람 시점·오류 제보·문의·교사 추가 시간을 어떤 대상·기간·비교군으로 재나요? 기록 구현과 참여 교사·보호자 모집은 누가 맡나요? | 근거 ⑧ ‘검증 범위와 측정 한계’ · `tests/integration/api/test_daily_notes.py:688-719,809-821` · `apps/api/app/modules/daily_notes/events.py:19-26` |
