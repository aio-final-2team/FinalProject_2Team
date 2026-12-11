import { createBrowserRouter, Navigate, useParams, useSearchParams } from "react-router";
import type { ReactNode } from "react";
import { useRequest } from "@/api/requests";
import { dateLabel } from "@/domain/notes";
import { Guard } from "@/features/common/Guard";
import { RoleLayout } from "@/layouts/RoleLayout";
import { ClassConsentsPage } from "@/features/consent/ClassConsentsPage";
import { InboxPage } from "@/features/inbox/InboxPage";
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
import { ParentBusPage, ParentConsultationsPage } from "@/features/parent/ParentFeaturePages";

/** 같은 요청을 독립 상세나 유치온 친구 대화에서 열어도 원본 날짜를 보여 준다. */
function ParentRequestOrigin({ children }: { children: ReactNode }) {
  const { requestId } = useParams();
  const [params] = useSearchParams();
  const threadId = requestId ?? params.get("r") ?? undefined;
  const { data } = useRequest(threadId);
  const source = data?.request.source_note;
  return (
    <>
      {source && (
        <div className="mx-auto max-w-[680px] px-4 pt-4">
          <p className="rounded-xl bg-tint px-4 py-3 text-callout font-semibold text-accent-ink">
            {dateLabel(source.note_date)} 알림장에 남긴 질문이에요.
          </p>
        </div>
      )}
      {children}
    </>
  );
}

/** 주소 목록: Docs/Step2/유치온_T12_화면지도.md 1.4 */
export const router = createBrowserRouter([
  { path: "/", element: <Navigate to="/login" replace /> },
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
      { path: "home", element: <TeacherHome /> },
      { path: "records", element: <RecordsPage /> },
      { path: "notifications", element: <TeacherNotifications /> },
      { path: "notes", element: <NotebookPage /> },
      { path: "photos", element: SHOW_OPTIONAL_FEATURES ? <PhotoPage /> : <Navigate to="/teacher/notes" replace /> },
      { path: "notes/:noteId", element: <NoteDetail /> },
      { path: "soon/:key", element: <SoonPage /> },
      { path: "class", element: <ClassPage /> },
      { path: "class/:id", element: <DocumentPage /> },
      { path: "care", element: <CarePage /> },
      { path: "feed", element: <FeedScreen role="teacher" /> },
      { path: "memory", element: <MemoryPage /> },
      { path: "calendar", element: <CalendarPage /> },
      { path: "busy", element: <BusyPage /> },
      { path: "ask", element: <AskPage /> },
      { path: "notify-settings", element: <NotifySettingsPage /> },
      { path: "class-consents", element: <ClassConsentsPage role="teacher" /> },
      { path: "join-requests", element: <JoinRequestsPage /> },
      { path: "invites", element: <InvitesPage /> },
      /* 문의·민원 받은함은 11/27 범위 밖(알림장과 따로). 주소만 남겨 둔다 */
      { path: "inbox", element: <InboxPage role="teacher" /> },
      { path: "inbox/ai/:requestId", element: <AiAnsweredPage role="teacher" /> },
      { path: "inbox/:cardId", element: <InboxPage role="teacher" /> },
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
      { path: "requests/new", element: <ParentRequestOrigin><NewRequestPage /></ParentRequestOrigin> },
      { path: "requests/:requestId", element: <ParentRequestOrigin><RequestDetailPage /></ParentRequestOrigin> },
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
