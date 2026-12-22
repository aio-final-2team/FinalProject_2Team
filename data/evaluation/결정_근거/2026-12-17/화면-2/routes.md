역할별 주소 선언을 모았어요. 주소 이동·조건부 화면·준비 안내를 함께 표시했어요. 실제 화면 수나 작업 성공 수는 아니에요. [원본](results.json)

| 역할 | 주소 | 코드가 정한 동작 | 화면 파일 | 근거 |
| --- | --- | --- | --- | --- |
| 공통 | `/` | 주소 이동 · `/login` | — | A `apps/web/src/app/router.tsx:50` |
| 공통 | `/login` | 화면 선언 | `apps/web/src/features/login/LoginPage.tsx` | A `apps/web/src/app/router.tsx:51` |
| 공통 | `/signup` | 화면 선언 | `apps/web/src/features/account/SignupFlow.tsx` | A `apps/web/src/app/router.tsx:53` |
| 공통 | `/signup/start` | 화면 선언 | `apps/web/src/features/account/StartPage.tsx` | A `apps/web/src/app/router.tsx:54` |
| 공통 | `/signup/director` | 화면 선언 | `apps/web/src/features/account/DirectorSignup.tsx` | A `apps/web/src/app/router.tsx:55` |
| 공통 | `/signup/join` | 화면 선언 | `apps/web/src/features/account/JoinPage.tsx` | A `apps/web/src/app/router.tsx:56` |
| 공통 | `/auth/kakao/callback` | 화면 선언 | `apps/web/src/features/account/KakaoCallback.tsx` | A `apps/web/src/app/router.tsx:57` |
| 공통 | `/consents/agree` | 화면 선언 | `apps/web/src/features/consent/ConsentAgreePage.tsx` | A `apps/web/src/app/router.tsx:58` |
| 공통 | `/consents` | 화면 선언 | `apps/web/src/features/consent/ConsentsPage.tsx` | A `apps/web/src/app/router.tsx:67` |
| 공통 | `/account` | 화면 선언 | `apps/web/src/features/account/AccountPage.tsx` | A `apps/web/src/app/router.tsx:68` |
| 담임 | `/teacher/home` | 화면 선언 | `apps/web/src/features/teacher/TeacherHome.tsx` | A `apps/web/src/app/router.tsx:81` |
| 담임 | `/teacher/records` | 화면 선언 | `apps/web/src/features/records/RecordsPage.tsx` | A `apps/web/src/app/router.tsx:82` |
| 담임 | `/teacher/notifications` | 화면 선언 | `apps/web/src/features/common/NotificationList.tsx` | A `apps/web/src/app/router.tsx:83` |
| 담임 | `/teacher/notes` | 화면 선언 | `apps/web/src/features/notes/notebook.tsx` | A `apps/web/src/app/router.tsx:84` |
| 담임 | `/teacher/photos` | 조건부 화면 · 조건 밖 이동: `/teacher/notes` | `apps/web/src/features/notes/photos/PhotoPage.tsx` | A `apps/web/src/app/router.tsx:85` |
| 담임 | `/teacher/notes/:noteId` | 화면 선언 | `apps/web/src/features/notes/NoteDetail.tsx` | A `apps/web/src/app/router.tsx:86` |
| 담임 | `/teacher/soon/:key` | 준비 안내 | `apps/web/src/features/teacher/SoonPage.tsx` | A `apps/web/src/app/router.tsx:87` |
| 담임 | `/teacher/class` | 화면 선언 | `apps/web/src/features/teacher/ClassPage.tsx` | A `apps/web/src/app/router.tsx:88` |
| 담임 | `/teacher/class/:id` | 화면 선언 | `apps/web/src/features/teacher/DocumentPage.tsx` | A `apps/web/src/app/router.tsx:89` |
| 담임 | `/teacher/care` | 화면 선언 | `apps/web/src/features/care/CarePage.tsx` | A `apps/web/src/app/router.tsx:90` |
| 담임 | `/teacher/feed` | 화면 선언 | `apps/web/src/features/feed/FeedScreen.tsx` | A `apps/web/src/app/router.tsx:91` |
| 담임 | `/teacher/memory` | 화면 선언 | `apps/web/src/features/teacher/MemoryPage.tsx` | A `apps/web/src/app/router.tsx:92` |
| 담임 | `/teacher/calendar` | 화면 선언 | `apps/web/src/features/teacher/CalendarPage.tsx` | A `apps/web/src/app/router.tsx:93` |
| 담임 | `/teacher/busy` | 화면 선언 | `apps/web/src/features/teacher/BusyPage.tsx` | A `apps/web/src/app/router.tsx:94` |
| 담임 | `/teacher/ask` | 화면 선언 | `apps/web/src/features/teacher/AskPage.tsx` | A `apps/web/src/app/router.tsx:95` |
| 담임 | `/teacher/notify-settings` | 화면 선언 | `apps/web/src/features/teacher/NotifySettingsPage.tsx` | A `apps/web/src/app/router.tsx:96` |
| 담임 | `/teacher/class-consents` | 화면 선언 | `apps/web/src/features/consent/ClassConsentsPage.tsx` | A `apps/web/src/app/router.tsx:97` |
| 담임 | `/teacher/join-requests` | 화면 선언 | `apps/web/src/features/account/JoinRequestsPage.tsx` | A `apps/web/src/app/router.tsx:98` |
| 담임 | `/teacher/invites` | 화면 선언 | `apps/web/src/features/account/InvitesPage.tsx` | A `apps/web/src/app/router.tsx:99` |
| 담임 | `/teacher/inbox` | 화면 선언 | `apps/web/src/features/inbox/InboxPage.tsx` | A `apps/web/src/app/router.tsx:101` |
| 담임 | `/teacher/inbox/ai/:requestId` | 화면 선언 | `apps/web/src/features/inbox/AiAnsweredPage.tsx` | A `apps/web/src/app/router.tsx:102` |
| 담임 | `/teacher/inbox/:cardId` | 화면 선언 | `apps/web/src/features/inbox/InboxPage.tsx` | A `apps/web/src/app/router.tsx:103` |
| 원장 | `/director/overview` | 화면 선언 | `apps/web/src/features/director/OverviewPage.tsx` | A `apps/web/src/app/router.tsx:116` |
| 원장 | `/director/care` | 화면 선언 | `apps/web/src/features/care/CarePage.tsx` | A `apps/web/src/app/router.tsx:117` |
| 원장 | `/director/notifications` | 화면 선언 | `apps/web/src/features/common/NotificationList.tsx` | A `apps/web/src/app/router.tsx:118` |
| 원장 | `/director/memory` | 화면 선언 | `apps/web/src/features/teacher/MemoryPage.tsx` | A `apps/web/src/app/router.tsx:119` |
| 원장 | `/director/feed` | 화면 선언 | `apps/web/src/features/feed/FeedScreen.tsx` | A `apps/web/src/app/router.tsx:120` |
| 원장 | `/director/class-consents` | 화면 선언 | `apps/web/src/features/consent/ClassConsentsPage.tsx` | A `apps/web/src/app/router.tsx:121` |
| 원장 | `/director/join-requests` | 화면 선언 | `apps/web/src/features/account/JoinRequestsPage.tsx` | A `apps/web/src/app/router.tsx:122` |
| 원장 | `/director/invites` | 화면 선언 | `apps/web/src/features/account/InvitesPage.tsx` | A `apps/web/src/app/router.tsx:123` |
| 원장 | `/director/setup` | 화면 선언 | `apps/web/src/features/account/SetupPage.tsx` | A `apps/web/src/app/router.tsx:124` |
| 원장 | `/director/inbox` | 화면 선언 | `apps/web/src/features/inbox/InboxPage.tsx` | A `apps/web/src/app/router.tsx:125` |
| 원장 | `/director/inbox/ai/:requestId` | 화면 선언 | `apps/web/src/features/inbox/AiAnsweredPage.tsx` | A `apps/web/src/app/router.tsx:126` |
| 원장 | `/director/inbox/:cardId` | 화면 선언 | `apps/web/src/features/inbox/InboxPage.tsx` | A `apps/web/src/app/router.tsx:127` |
| 보호자 | `/parent/home` | 화면 선언 | `apps/web/src/features/parent/ParentHome.tsx` | A `apps/web/src/app/router.tsx:140` |
| 보호자 | `/parent/notifications` | 화면 선언 | `apps/web/src/features/parent/NotificationsPage.tsx` | A `apps/web/src/app/router.tsx:141` |
| 보호자 | `/parent/memory` | 화면 선언 | `apps/web/src/features/teacher/MemoryPage.tsx` | A `apps/web/src/app/router.tsx:142` |
| 보호자 | `/parent/feed` | 화면 선언 | `apps/web/src/features/feed/FeedScreen.tsx` | A `apps/web/src/app/router.tsx:143` |
| 보호자 | `/parent/album` | 주소 이동 · `/parent/feed?tab=mine` | — | A `apps/web/src/app/router.tsx:144` |
| 보호자 | `/parent/requests` | 화면 선언 | `apps/web/src/features/parent/RequestsPage.tsx` | A `apps/web/src/app/router.tsx:145` |
| 보호자 | `/parent/requests/new` | 화면 선언 | `apps/web/src/features/parent/NewRequestPage.tsx` | A `apps/web/src/app/router.tsx:146` |
| 보호자 | `/parent/requests/:requestId` | 화면 선언 | `apps/web/src/features/parent/RequestDetailPage.tsx` | A `apps/web/src/app/router.tsx:147` |
| 보호자 | `/parent/consultations` | 화면 선언 | `apps/web/src/features/parent/ParentFeaturePages.tsx` | A `apps/web/src/app/router.tsx:148` |
| 보호자 | `/parent/bus` | 조건부 화면 · 조건 밖 이동: `/parent/home` | `apps/web/src/features/parent/ParentFeaturePages.tsx` | A `apps/web/src/app/router.tsx:149` |
| 공통 | `*` | 오류 안내 | — | A `apps/web/src/app/router.tsx:153` |
