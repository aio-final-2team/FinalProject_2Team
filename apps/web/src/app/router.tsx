import { createBrowserRouter, Navigate, useLocation } from "react-router";
import { DraftLeaveGuard } from "@/components/DraftLeaveGuard";

/** 옛 새 요청 주소 → 버디. 끝난 요청의 '이어서 새로 말하기'가 넘긴 종류(type)와 앞 요청(prev)을 지키도록 쿼리를 그대로 붙인다 */
function ToBuddy() {
  const { search } = useLocation();
  return <Navigate to={`/parent/buddy${search}`} replace />;
}
import { lazy } from "react";
import { HOME, useSession } from "@/app/session";
import { Guard } from "@/features/common/Guard";
import { RoleLayout } from "@/layouts/RoleLayout";
const ClassConsentsPage = lazy(() => import("@/features/consent/ClassConsentsPage").then((m) => ({ default: m.ClassConsentsPage })));
const InboxPage = lazy(() => import("@/features/inbox/InboxPage").then((m) => ({ default: m.InboxPage })));
const ReviewsPage = lazy(() => import("@/features/reviews/ReviewsPage").then((m) => ({ default: m.ReviewsPage })));
const AiAnsweredPage = lazy(() => import("@/features/inbox/AiAnsweredPage").then((m) => ({ default: m.AiAnsweredPage })));
const LoginPage = lazy(() => import("@/features/login/LoginPage").then((m) => ({ default: m.LoginPage })));
const NoteDetail = lazy(() => import("@/features/notes/NoteDetail").then((m) => ({ default: m.NoteDetail })));
const TeacherHome = lazy(() => import("@/features/teacher/TeacherHome").then((m) => ({ default: m.TeacherHome })));
const SoonPage = lazy(() => import("@/features/teacher/SoonPage").then((m) => ({ default: m.SoonPage })));
const PhotoPage = lazy(() => import("@/features/notes/photos/PhotoPage").then((m) => ({ default: m.PhotoPage })));
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
const CarePage = lazy(() => import("@/features/care/CarePage").then((m) => ({ default: m.CarePage })));
const ClassPage = lazy(() => import("@/features/teacher/ClassPage").then((m) => ({ default: m.ClassPage })));
const FeedScreen = lazy(() => import("@/features/feed/FeedScreen").then((m) => ({ default: m.FeedScreen })));
const ConsentsPage = lazy(() => import("@/features/consent/ConsentsPage").then((m) => ({ default: m.ConsentsPage })));
const ConsentAgreePage = lazy(() => import("@/features/consent/ConsentAgreePage").then((m) => ({ default: m.ConsentAgreePage })));
import { RouteError } from "@/components/RouteError";
const OverviewPage = lazy(() => import("@/features/director/OverviewPage").then((m) => ({ default: m.OverviewPage })));
const DocumentPage = lazy(() => import("@/features/teacher/DocumentPage").then((m) => ({ default: m.DocumentPage })));
const MemoryPage = lazy(() => import("@/features/teacher/MemoryPage").then((m) => ({ default: m.MemoryPage })));
const CalendarPage = lazy(() => import("@/features/teacher/CalendarPage").then((m) => ({ default: m.CalendarPage })));
const BusyPage = lazy(() => import("@/features/teacher/BusyPage").then((m) => ({ default: m.BusyPage })));
const AskPage = lazy(() => import("@/features/teacher/AskPage").then((m) => ({ default: m.AskPage })));
const NotifySettingsPage = lazy(() => import("@/features/teacher/NotifySettingsPage").then((m) => ({ default: m.NotifySettingsPage })));
const TeacherNotifications = lazy(() => import("@/features/common/NotificationList").then((m) => ({ default: m.TeacherNotifications })));
const NotebookPage = lazy(() => import("@/features/notes/notebook").then((m) => ({ default: m.NotebookPage })));
const RecordsPage = lazy(() => import("@/features/records/RecordsPage").then((m) => ({ default: m.RecordsPage })));
const ParentHome = lazy(() => import("@/features/parent/ParentHome").then((m) => ({ default: m.ParentHome })));
const NewRequestPage = lazy(() => import("@/features/parent/NewRequestPage").then((m) => ({ default: m.NewRequestPage })));
const NotificationsPage = lazy(() => import("@/features/parent/NotificationsPage").then((m) => ({ default: m.NotificationsPage })));
const RequestDetailPage = lazy(() => import("@/features/parent/RequestDetailPage").then((m) => ({ default: m.RequestDetailPage })));
const RequestsPage = lazy(() => import("@/features/parent/RequestsPage").then((m) => ({ default: m.RequestsPage })));
const FaceEnrollment = lazy(() => import("@/features/face/FaceEnrollment").then((m) => ({ default: m.FaceEnrollment })));
import { StaffLayout } from "@/layouts/StaffLayout";
const StateView = lazy(() => import("@/components/StateView").then((m) => ({ default: m.StateView })));
const AccountPage = lazy(() => import("@/features/account/AccountPage").then((m) => ({ default: m.AccountPage })));
const DirectorSignup = lazy(() => import("@/features/account/DirectorSignup").then((m) => ({ default: m.DirectorSignup })));
const InvitesPage = lazy(() => import("@/features/account/InvitesPage").then((m) => ({ default: m.InvitesPage })));
const JoinPage = lazy(() => import("@/features/account/JoinPage").then((m) => ({ default: m.JoinPage })));
const JoinRequestsPage = lazy(() => import("@/features/account/JoinRequestsPage").then((m) => ({ default: m.JoinRequestsPage })));
const KakaoCallback = lazy(() => import("@/features/account/KakaoCallback").then((m) => ({ default: m.KakaoCallback })));
const SetupPage = lazy(() => import("@/features/account/SetupPage").then((m) => ({ default: m.SetupPage })));
const SignupFlow = lazy(() => import("@/features/account/SignupFlow").then((m) => ({ default: m.SignupFlow })));
const StartPage = lazy(() => import("@/features/account/StartPage").then((m) => ({ default: m.StartPage })));
const V2Frame = lazy(() => import("@/v2/V2Screen").then((m) => ({ default: m.V2Frame })));
const V2Screen = lazy(() => import("@/v2/V2Screen").then((m) => ({ default: m.V2Screen })));
const DocumentV2 = lazy(() => import("@/v2/live/DocumentV2"));
const CareV2 = lazy(() => import("@/v2/live/CareV2"));
const AskV2 = lazy(() => import("@/v2/live/AskV2"));
const ParentV2Layout = lazy(() => import("@/v2/parent/ParentV2Layout").then((m) => ({ default: m.ParentV2Layout })));
const HomeP2 = lazy(() => import("@/v2/parent/HomeV2"));
const BusP2 = lazy(() => import("@/v2/parent/BusLine").then((m) => ({ default: m.BusPage })));
const AllP2 = lazy(() => import("@/v2/parent/MoreV2").then((m) => ({ default: m.AllV2 })));
const MeP2 = lazy(() => import("@/v2/parent/MoreV2").then((m) => ({ default: m.MeV2 })));
const CareHistoryP2 = lazy(() => import("@/v2/parent/CareHistoryV2"));
const ScheduleP2 = lazy(() => import("@/v2/parent/MoreV2").then((m) => ({ default: m.ScheduleV2 })));
const MealsP2 = lazy(() => import("@/v2/parent/WeekMeals"));
const DocsP2 = lazy(() => import("@/v2/parent/DocsV2"));
const NoticeP2 = lazy(() => import("@/v2/parent/MoreV2").then((m) => ({ default: m.NoticeV2 })));
const AlertsP2 = lazy(() => import("@/v2/parent/MoreV2").then((m) => ({ default: m.AlertsV2 })));
const BuddyP2 = lazy(() => import("@/v2/parent/BuddyV2"));
const NoteP2 = lazy(() => import("@/v2/parent/NoteV2"));
const FeedP2 = lazy(() => import("@/v2/parent/FeedV2"));
const ChildP2 = lazy(() => import("@/v2/parent/ChildProfileV2"));
const ConsultRoomP2 = lazy(() => import("@/v2/parent/ConsultRoomV2").then((m) => ({ default: m.ConsultRoomV2 })));
const ConsultP2 = lazy(() => import("@/v2/parent/AlbumConsultV2").then((m) => ({ default: m.ConsultV2 })));
const RequestsP2 = lazy(() => import("@/v2/parent/RequestsV2").then((m) => ({ default: m.RequestsV2 })));
const RequestP2 = lazy(() => import("@/v2/parent/RequestsV2").then((m) => ({ default: m.RequestDetailV2 })));
const InboxSplit = lazy(() => import("@/v2/live/InboxSplit"));
const AiAnsweredV2 = lazy(() => import("@/v2/live/AiAnsweredV2"));
const ReviewRedirect = lazy(() => import("@/v2/live/ReviewsV2").then((m) => ({ default: m.ReviewRedirect })));
const FacesV2 = lazy(() => import("@/v2/live/FacesV2"));
const PhotosV2 = lazy(() => import("@/v2/live/PhotosV2"));
const FeedV2 = lazy(() => import("@/v2/live/FeedV2"));
const ChildV2 = lazy(() => import("@/v2/live/ChildV2"));
const NoteCheckV2 = lazy(() => import("@/v2/live/NoteCheckV2"));
const NoteRouteResolver = lazy(() => import("@/v2/live/NoteRouteResolver"));
const NotesFlowV2 = lazy(() => import("@/v2/live/NotesFlowV2"));
const SentV2 = lazy(() => import("@/v2/live/NotesFlowV2").then((m) => ({ default: m.SentV2 })));
const BusyV2 = lazy(() => import("@/v2/live/BusyV2"));
const CalendarV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.CalendarV2 })));
const NoticesV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.NoticesV2 })));
const ConsentsV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.ConsentsV2 })));
const ConsultsV2 = lazy(() => import("@/v2/live/ConsultV2").then((m) => ({ default: m.ConsultsV2 })));
const ConsultV2 = lazy(() => import("@/v2/live/ConsultV2").then((m) => ({ default: m.ConsultV2 })));
const BusV2 = lazy(() => import("@/v2/live/BusV2").then((m) => ({ default: m.BusV2 })));
const FaceStatusV2 = lazy(() => import("@/v2/live/FaceStatusV2").then((m) => ({ default: m.FaceStatusV2 })));
const JoinV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.JoinV2 })));
const MealsV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.MealsV2 })));
const MeV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.MeV2 })));
const MemoryV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.MemoryV2 })));
const NotificationsV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.NotificationsV2 })));
const NotifySettingsV2 = lazy(() => import("@/v2/live/MoreV2").then((m) => ({ default: m.NotifySettingsV2 })));
const PastList = lazy(() => import("@/v2/live/SentNotesV2").then((m) => ({ default: m.PastList })));
const SentList = lazy(() => import("@/v2/live/SentNotesV2").then((m) => ({ default: m.SentList })));
const SentOne = lazy(() => import("@/v2/live/SentNotesV2").then((m) => ({ default: m.SentOne })));
const ParentConsultationsPage = lazy(() => import("@/features/parent/ParentFeaturePages").then((m) => ({ default: m.ParentConsultationsPage })));

function RootEntry() {
  const { role, account } = useSession();
  return <Navigate to={role ? HOME[role] : account ? "/signup/start" : "/login"} replace />;
}

/** 주소 목록: Docs/Step2/유치온_T12_화면지도.md 1.4 */
export const router = createBrowserRouter([{ element: <DraftLeaveGuard />, children: [
  { path: "/", element: <RootEntry /> },
  { path: "/login", element: <LoginPage />, errorElement: <RouteError /> },
  /* 가입: 휴대폰 인증 → 계정 → 원장은 원 열기, 선생님·보호자는 초대 코드. 시연 계정 로그인은 그대로 둔다 */
  { path: "/signup", element: <SignupFlow />, errorElement: <RouteError /> },
  { path: "/signup/start", element: <StartPage />, errorElement: <RouteError /> },
  { path: "/signup/director", element: <DirectorSignup />, errorElement: <RouteError /> },
  { path: "/signup/join", element: <JoinPage />, errorElement: <RouteError /> },
  { path: "/auth/kakao/callback", element: <KakaoCallback />, errorElement: <RouteError /> },
  { path: "/consents/agree", element: <Guard allow={["teacher", "director", "parent"]} skipConsent><ConsentAgreePage /></Guard>, errorElement: <RouteError /> },
  {
    element: (
      <Guard allow={["teacher", "director", "parent"]}>
        <RoleLayout />
      </Guard>
    ),
    errorElement: <RouteError />,
    children: [
      { path: "/consents", element: <ConsentsPage /> },
      { path: "/account", element: <AccountPage /> },
    ],
  },
  {
    path: "/teacher",
    errorElement: <RouteError />,
    element: (
      <Guard allow={["teacher"]}>
        <StaffLayout role="teacher" />
      </Guard>
    ),
    children: [
      { index: true, element: <Navigate to="home" replace /> },
      /* 12/18 리뉴얼: 틀(StaffLayout)은 그대로, 안 페이지는 캔버스 v2 화면(가짜 내용, 데이터 연결 전) */
      { path: "home", element: <V2Screen name="V2T01Busy" /> },
      { path: "child", element: <V2Frame needsClass><ChildV2 /></V2Frame> }, /* 12/21 v2 아이 한 명 */
      /* 리뉴얼 전 화면(비교용, 메뉴에는 안 보임) */
      { path: "old/home", element: <TeacherHome /> },
      { path: "old/notes", element: <NotebookPage /> },
      { path: "old/records", element: <RecordsPage /> },
      { path: "old/photos", element: <PhotoPage /> },
      { path: "old/ask", element: <AskPage /> },
      { path: "all", element: <V2Screen name="V2T22All" /> },
      { path: "records", element: <Navigate to="/teacher/home?record=1" replace /> }, /* 12/21 기록은 시트 하나로(RecordSheet). 팀 화면은 old/records */
      { path: "notifications", element: <V2Frame><NotificationsV2 /></V2Frame> },
      { path: "old/notifications", element: <TeacherNotifications /> },
      { path: "notes", element: <V2Frame needsClass><NotesFlowV2 /></V2Frame> },
      { path: "notes/activity", element: <Navigate to="/teacher/notes" replace /> },
      { path: "notes/check", element: <V2Frame needsClass><NoteCheckV2 /></V2Frame> },
      { path: "notes/send", element: <Navigate to="/teacher/notes/check" replace /> },
      { path: "notes/sent", element: <V2Frame needsClass><SentV2 /></V2Frame> },
      { path: "notes/history", element: <V2Frame needsClass><SentList /></V2Frame> },
      { path: "notes/history/:childId", element: <V2Frame needsClass><SentOne /></V2Frame> },
      { path: "notes/past", element: <V2Frame needsClass><PastList /></V2Frame> },
      { path: "notes/revisions/:reviewId", element: <Navigate to="/teacher/notes" replace /> },
      { path: "photos", element: SHOW_OPTIONAL_FEATURES ? <V2Frame needsClass><PhotosV2 /></V2Frame> : <Navigate to="/teacher/notes" replace /> }, /* 12/21 v2 사진(오늘 할 일 + 지난 6일 앨범, 팀 기존 화면은 old/photos) */
      { path: "photos/new", element: <Navigate to="/teacher/photos" replace /> },
      { path: "reviews", element: <V2Frame><ReviewRedirect /></V2Frame> }, /* 12/28 모아 보는 페이지는 없앴다. 옛 주소는 그 일을 하는 곳으로 */
      { path: "checks", element: <V2Frame><ReviewRedirect /></V2Frame> },
      { path: "checks/:reviewId", element: <V2Frame><ReviewRedirect /></V2Frame> },
      { path: "old/reviews", element: <ReviewsPage role="teacher" /> },
      { path: "notes/:noteId", element: <NoteRouteResolver /> },
      { path: "old/notes/:noteId", element: <NoteDetail /> },
      { path: "soon/:key", element: <SoonPage /> },
      { path: "class", element: <V2Frame><MealsV2 /></V2Frame> },
      { path: "old/class", element: <ClassPage /> },
      { path: "class/:id", element: <V2Frame><DocumentV2 /></V2Frame> }, /* 12/22 v2 가정통신문 원문(팀 화면은 old/class/:id) */
      { path: "old/class/:id", element: <DocumentPage /> },
      { path: "care", element: <V2Frame needsClass><CareV2 /></V2Frame> },
      { path: "old/care", element: <CarePage /> },
      { path: "feed", element: <V2Frame><FeedV2 /></V2Frame> }, /* 12/21 v2 반 피드 → 12/23 원 소식(선생님은 반 피드를 열 수 없음) */
      { path: "memory", element: <V2Frame><MemoryV2 /></V2Frame> },
      { path: "old/memory", element: <MemoryPage /> },
      { path: "calendar", element: <V2Frame><CalendarV2 /></V2Frame> },
      { path: "notices", element: <V2Frame><NoticesV2 /></V2Frame> }, /* 12/21 가정통신문: 자료 올리는 단 한 곳 */
      { path: "old/calendar", element: <CalendarPage /> },
      { path: "busy", element: <V2Frame><BusyV2 /></V2Frame> },
      { path: "old/busy", element: <BusyPage /> },
      { path: "ask", element: <V2Frame><AskV2 /></V2Frame> },
      { path: "notify-settings", element: <V2Frame><NotifySettingsV2 /></V2Frame> },
      { path: "me", element: <V2Frame><MeV2 /></V2Frame> },
      { path: "old/notify-settings", element: <NotifySettingsPage /> },
      { path: "class-consents", element: <V2Frame needsClass><ConsentsV2 /></V2Frame> },
      { path: "bus", element: <V2Frame><BusV2 /></V2Frame> }, /* 12/23 통학버스 운행(선생님이 시작·끝내기) */
      { path: "class-faces", element: <V2Frame needsClass><FaceStatusV2 /></V2Frame> }, /* 12/22 얼굴 등록 현황(#570 API) */
      { path: "consults", element: <V2Frame><ConsultsV2 /></V2Frame> }, /* 12/22 상담 목록·상세 */
      { path: "consults/:requestId", element: <V2Frame><ConsultV2 /></V2Frame> },
      { path: "old/class-consents", element: <ClassConsentsPage role="teacher" /> },
      { path: "join-requests", element: <V2Frame><JoinV2 /></V2Frame> },
      { path: "old/join-requests", element: <JoinRequestsPage /> },
      { path: "invites", element: <InvitesPage /> },
      /* 문의·민원 받은함은 11/27 범위 밖(알림장과 따로). 주소만 남겨 둔다 */
      { path: "inbox", element: <InboxSplit /> }, /* 12/23 PC는 목록+상세 나눠 보기 */
      { path: "photos/faces", element: <V2Frame needsClass><FacesV2 /></V2Frame> },
      { path: "inbox/ai/:requestId", element: <V2Frame><AiAnsweredV2 /></V2Frame> }, /* 12/22 AI가 바로 답한 문의(v2) */
      { path: "inbox/:cardId", element: <InboxSplit /> },
      /* 12/22 태웅님 #569 점검: 새 받은함에 없는 판단 필요·보류·거절은 옛 받은함에서 */
      { path: "old/inbox", element: <InboxPage role="teacher" base="/teacher/old/inbox" /> },
      { path: "old/inbox/ai/:requestId", element: <AiAnsweredPage role="teacher" /> },
      { path: "old/inbox/:cardId", element: <InboxPage role="teacher" base="/teacher/old/inbox" /> },
    ],
  },
  {
    path: "/director",
    errorElement: <RouteError />,
    element: (
      <Guard allow={["director"]}>
        <StaffLayout role="director" />
      </Guard>
    ),
    children: [
      { index: true, element: <Navigate to="overview" replace /> },
      { path: "overview", element: <OverviewPage /> },
      { path: "reviews", element: <ReviewsPage role="director" /> },
      { path: "care", element: <CarePage role="director" /> },
      { path: "notifications", element: <TeacherNotifications role="director" /> },
      { path: "memory", element: <MemoryPage role="director" /> },
      { path: "feed", element: <FeedScreen role="director" /> },
      { path: "class-consents", element: <ClassConsentsPage role="director" /> },
      { path: "join-requests", element: <JoinRequestsPage /> },
      { path: "invites", element: <InvitesPage /> },
      { path: "setup", element: <SetupPage /> },
      { path: "inbox", element: <InboxPage role="director" /> },
      { path: "inbox/ai/:requestId", element: <AiAnsweredPage role="director" /> },
      { path: "inbox/:cardId", element: <InboxPage role="director" /> },
      { path: "notices", element: <V2Frame><NoticesV2 /></V2Frame> }, /* 12/28 올린 자료 다시 보기: 선생님과 같은 목록·원문 */
      { path: "class/:id", element: <V2Frame><DocumentV2 /></V2Frame> },
      { path: "calendar", element: <V2Frame><CalendarV2 /></V2Frame> }, /* 12/28 쉬는 날(휴원·방학)은 원장님이 정해요 */
      { path: "ask", element: <V2Frame><AskV2 /></V2Frame> }, /* 12/28 선생님과 같은 묻기 창. 말로 시키면 확인 카드 */
    ],
  },
  {
    path: "/parent",
    errorElement: <RouteError />,
    element: (
      <Guard allow={["parent"]}>
        <ParentV2Layout />
      </Guard>
    ),
    children: [
      { index: true, element: <Navigate to="home" replace /> },
      /* 12/22 학부모 v2: 캔버스 P줄(P1~P13). 버스·AI 기억·동의는 아직 팀 화면, 옛 화면은 old/ 아래 */
      { path: "home", element: <HomeP2 /> },
      { path: "notes/:date", element: <NoteP2 /> },
      { path: "all", element: <AllP2 /> },
      { path: "all/care-history", element: <CareHistoryP2 /> },
      { path: "all/meals", element: <MealsP2 /> }, /* 12/29 식단표와 가정통신문을 선생님처럼 따로 */
      { path: "all/docs", element: <DocsP2 /> },
      { path: "all/me", element: <MeP2 /> },
      /* 12/24 QA: 계정·동의를 옛 틀(/account·/consents)로 열면 아래 탭에 '내 정보' 시트 버튼이 또 나와서, 학부모는 새 틀 안에서 연다 */
      { path: "all/account", element: <AccountPage /> },
      { path: "all/consents", element: <ConsentsPage /> },
      { path: "schedule", element: <ScheduleP2 /> },
      { path: "notice/:id", element: <NoticeP2 /> }, /* 12/24 원 일정 출처 통신문 원문 */
      { path: "buddy", element: <BuddyP2 /> },
      { path: "old/home", element: <ParentHome /> },
      { path: "old/notifications", element: <NotificationsPage /> },
      { path: "old/requests", element: <RequestsPage /> },
      { path: "old/requests/new", element: <NewRequestPage /> },
      { path: "notifications", element: <AlertsP2 /> },
      { path: "children/:childId/face-enrollment", element: <FaceEnrollment /> },
      { path: "memory", element: <MemoryPage role="parent" /> },
      { path: "feed", element: <FeedP2 /> },
      { path: "old/feed", element: <FeedScreen role="parent" /> },
      { path: "child", element: <ChildP2 /> },
      { path: "album", element: <Navigate to="/parent/child" replace /> },
      { path: "requests", element: <RequestsP2 /> },
      { path: "requests/new", element: <ToBuddy /> }, /* #681 5번: ?type·prev를 그대로 넘긴다 */
      { path: "requests/:requestId", element: <RequestP2 /> },
      { path: "old/requests/:requestId", element: <RequestDetailPage /> },
      { path: "consultations", element: <ConsultP2 /> },
      { path: "consultations/:requestId/room", element: <ConsultRoomP2 /> },
      { path: "old/consultations", element: <ParentConsultationsPage /> },
      { path: "bus", element: SHOW_OPTIONAL_FEATURES ? <BusP2 /> : <Navigate to="/parent/home" replace /> },
    ],
  },
  {
    path: "*",
    element: (
      <div className="grid min-h-full place-items-center">
        <StateView kind="forbidden" audience="staff" title="없는 화면이에요" sub="주소를 확인해 주세요" />
      </div>
    ),
  },
]}]);
