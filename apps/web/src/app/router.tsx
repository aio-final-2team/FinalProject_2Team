import { createBrowserRouter, Navigate } from "react-router";
import { HOME, useSession } from "@/app/session";
import { Guard } from "@/features/common/Guard";
import { RoleLayout } from "@/layouts/RoleLayout";
import { ClassConsentsPage } from "@/features/consent/ClassConsentsPage";
import { InboxPage } from "@/features/inbox/InboxPage";
import { ReviewsPage } from "@/features/reviews/ReviewsPage";
import { AiAnsweredPage } from "@/features/inbox/AiAnsweredPage";
import { LoginPage } from "@/features/login/LoginPage";
import { NoteDetail } from "@/features/notes/NoteDetail";
import { TeacherHome } from "@/features/teacher/TeacherHome";
import { SoonPage } from "@/features/teacher/SoonPage";
import { PhotoPage } from "@/features/notes/photos/PhotoPage";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { CarePage } from "@/features/care/CarePage";
import { ClassPage } from "@/features/teacher/ClassPage";
import { FeedScreen } from "@/features/feed/FeedScreen";
import { ConsentsPage } from "@/features/consent/ConsentsPage";
import { ConsentAgreePage } from "@/features/consent/ConsentAgreePage";
import { RouteError } from "@/components/RouteError";
import { OverviewPage } from "@/features/director/OverviewPage";
import { DocumentPage } from "@/features/teacher/DocumentPage";
import { MemoryPage } from "@/features/teacher/MemoryPage";
import { CalendarPage } from "@/features/teacher/CalendarPage";
import { BusyPage } from "@/features/teacher/BusyPage";
import { AskPage } from "@/features/teacher/AskPage";
import { NotifySettingsPage } from "@/features/teacher/NotifySettingsPage";
import { TeacherNotifications } from "@/features/common/NotificationList";
import { NotebookPage } from "@/features/notes/notebook";
import { RecordsPage } from "@/features/records/RecordsPage";
import { ParentHome } from "@/features/parent/ParentHome";
import { NewRequestPage } from "@/features/parent/NewRequestPage";
import { NotificationsPage } from "@/features/parent/NotificationsPage";
import { RequestDetailPage } from "@/features/parent/RequestDetailPage";
import { RequestsPage } from "@/features/parent/RequestsPage";
import { ParentLayout } from "@/layouts/ParentLayout";
import { StaffLayout } from "@/layouts/StaffLayout";
import { StateView } from "@/components/StateView";
import { AccountPage } from "@/features/account/AccountPage";
import { DirectorSignup } from "@/features/account/DirectorSignup";
import { InvitesPage } from "@/features/account/InvitesPage";
import { JoinPage } from "@/features/account/JoinPage";
import { JoinRequestsPage } from "@/features/account/JoinRequestsPage";
import { KakaoCallback } from "@/features/account/KakaoCallback";
import { SetupPage } from "@/features/account/SetupPage";
import { SignupFlow } from "@/features/account/SignupFlow";
import { StartPage } from "@/features/account/StartPage";
import { V2App } from "@/v2/V2App";
import { V2Frame, V2Screen } from "@/v2/V2Screen";
import CareV2 from "@/v2/live/CareV2";
import AskV2 from "@/v2/live/AskV2";
import InboxV2 from "@/v2/live/InboxV2";
import ThreadV2 from "@/v2/live/ThreadV2";
import FacesV2 from "@/v2/live/FacesV2";
import PhotosV2 from "@/v2/live/PhotosV2";
import FeedV2 from "@/v2/live/FeedV2";
import ChildV2 from "@/v2/live/ChildV2";
import NoteCheckV2 from "@/v2/live/NoteCheckV2";
import NotesFlowV2, { SentV2 } from "@/v2/live/NotesFlowV2";
import { BusyV2, CalendarV2, NoticesV2, ConsentsV2, JoinV2, MealsV2, MeV2, MemoryV2, NotificationsV2, NotifySettingsV2 } from "@/v2/live/MoreV2";
import { PastList, SentList, SentOne } from "@/v2/live/SentNotesV2";
import { ParentBusPage, ParentConsultationsPage } from "@/features/parent/ParentFeaturePages";

function RootEntry() {
  const { role, account } = useSession();
  return <Navigate to={role ? HOME[role] : account ? "/signup/start" : "/login"} replace />;
}

/** 주소 목록: Docs/Step2/유치온_T12_화면지도.md 1.4 */
export const router = createBrowserRouter([
  /* 12/18 캔버스 v2 새 뼈대(기존 화면과 분리). 데이터 연결 전 가짜 내용 */
  { path: "/t2", element: <V2App />, errorElement: <RouteError /> },
  { path: "/t2/:screen", element: <V2App />, errorElement: <RouteError /> },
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
      { path: "child", element: <V2Frame><ChildV2 /></V2Frame> }, /* 12/21 v2 아이 한 명 */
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
      { path: "notes", element: <V2Frame><NotesFlowV2 /></V2Frame> },
      { path: "notes/activity", element: <Navigate to="/teacher/notes" replace /> },
      { path: "notes/check", element: <V2Frame><NoteCheckV2 /></V2Frame> },
      { path: "notes/send", element: <Navigate to="/teacher/notes/check" replace /> },
      { path: "notes/sent", element: <V2Frame><SentV2 /></V2Frame> },
      { path: "notes/history", element: <V2Frame><SentList /></V2Frame> },
      { path: "notes/history/:childId", element: <V2Frame><SentOne /></V2Frame> },
      { path: "notes/past", element: <V2Frame><PastList /></V2Frame> },
      { path: "photos", element: SHOW_OPTIONAL_FEATURES ? <V2Frame><PhotosV2 /></V2Frame> : <Navigate to="/teacher/notes" replace /> }, /* 12/21 v2 오늘 사진(팀 기존 화면은 old/photos) */
      { path: "photos/new", element: <Navigate to="/teacher/photos" replace /> },
      { path: "photos/tidy", element: <V2Screen name="V2T09Tidy" /> },
      { path: "photos/tag", element: <V2Screen name="V2T09Tag" /> },
      { path: "photos/post", element: <V2Screen name="V2T09Post" /> },
      { path: "photos/view", element: <V2Screen name="V2T10Viewer" /> },
      { path: "reviews", element: <Navigate to="/teacher/inbox?tab=ai" replace /> }, /* 12/21 검토함은 받은함 'AI 요청' 탭으로(팀 화면은 old/reviews) */
      { path: "old/reviews", element: <ReviewsPage role="teacher" /> },
      { path: "notes/:noteId", element: <NoteDetail /> },
      { path: "soon/:key", element: <SoonPage /> },
      { path: "class", element: <V2Frame><MealsV2 /></V2Frame> },
      { path: "old/class", element: <ClassPage /> },
      { path: "class/:id", element: <DocumentPage /> },
      { path: "care", element: <V2Frame><CareV2 /></V2Frame> },
      { path: "old/care", element: <CarePage /> },
      { path: "feed", element: <V2Frame><FeedV2 /></V2Frame> }, /* 12/21 v2 반 피드 */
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
      { path: "class-consents", element: <V2Frame><ConsentsV2 /></V2Frame> },
      { path: "old/class-consents", element: <ClassConsentsPage role="teacher" /> },
      { path: "join-requests", element: <V2Frame><JoinV2 /></V2Frame> },
      { path: "old/join-requests", element: <JoinRequestsPage /> },
      { path: "invites", element: <InvitesPage /> },
      /* 문의·민원 받은함은 11/27 범위 밖(알림장과 따로). 주소만 남겨 둔다 */
      { path: "inbox", element: <V2Frame><InboxV2 /></V2Frame> },
      { path: "photos/faces", element: <V2Frame><FacesV2 /></V2Frame> },
      { path: "inbox/thread", element: <V2Screen name="V2T13Thread" /> },
      { path: "inbox/ai/:requestId", element: <AiAnsweredPage role="teacher" /> },
      { path: "inbox/:cardId", element: <V2Frame><ThreadV2 /></V2Frame> },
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
    ],
  },
  {
    path: "/parent",
    errorElement: <RouteError />,
    element: (
      <Guard allow={["parent"]}>
        <ParentLayout />
      </Guard>
    ),
    children: [
      { index: true, element: <Navigate to="home" replace /> },
      { path: "home", element: <ParentHome /> },
      { path: "notifications", element: <NotificationsPage /> },
      { path: "memory", element: <MemoryPage role="parent" /> },
      { path: "feed", element: <FeedScreen role="parent" /> },
      { path: "album", element: <Navigate to="/parent/feed?tab=mine" replace /> },
      { path: "requests", element: <RequestsPage /> },
      { path: "requests/new", element: <NewRequestPage /> },
      { path: "requests/:requestId", element: <RequestDetailPage /> },
      { path: "consultations", element: <ParentConsultationsPage /> },
      { path: "bus", element: SHOW_OPTIONAL_FEATURES ? <ParentBusPage /> : <Navigate to="/parent/home" replace /> },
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
]);
