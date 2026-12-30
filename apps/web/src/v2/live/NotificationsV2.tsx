import { notificationPath as targetPath } from "@/domain/notificationTarget";
import { LoadFail, OnState } from "./OnState";
import { dayWord } from "./when";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Pill } from "./Icons";
import { kstDay, kstHm } from "@/api/staff";
import { usePushOpen } from "@/app/usePushOpen";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { TYPE_LABEL } from "@/api/requests";
import { failedPhotoPath } from "@/features/notes/photos/photoDate";
import { Head, Group } from "./MoreParts";

/* ── 알림 (기존 NotificationList). GET /notifications, 열면 읽음 POST /notifications/{id}/read. 가는 곳은 팀 알림 화면과 같은 규칙 ── */
export function notificationPath(n: Notification) {
  if (n.target) return targetPath(n, "teacher");
  if (n.kind === "class_photo_failed") return failedPhotoPath(n);
  if (n.kind === "care_requested" || n.kind === "cancelled" || n.kind === "care_handled") return "/teacher/care"; /* care_handled: 원장님이 처리한 요청도 돌봄 화면에서 본다 */
  /* 상담 취소는 받은함이 아니라 그 상담 화면으로(서버가 취소 사유와 다시 잡기 상태를 거기서 준다) */
  if (n.kind === "consultation_cancelled" && n.request_id) return `/teacher/consults/${n.request_id}`;
  /* 12/22 성주: 상담 종료 임박·늦어짐은 받은함이 아니라 상담 화면으로 */
  if ((n.kind === "consultation_ending" || n.kind === "consultation_delayed" || n.kind === "consultation_starting") && n.request_id) return `/teacher/consults/${n.request_id}`;
  if (n.kind === "feed_comment" && n.subject_id) return `/teacher/feed?post=${n.subject_id}`;
  if (n.subject_type === "daily_note") return "/teacher/notes/past";
  if (n.subject_type === "card" && n.subject_id) return `/teacher/inbox/${n.subject_id}`;
  return "/teacher/inbox";
}
/** 알림 아이콘은 눌러서 갈 화면에 맞춘다 */
const nic = (d: React.ReactNode) => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>;
const noteIcon = (to: string) => to.startsWith("/teacher/care") ? <Pill />
  : to.startsWith("/teacher/consults") ? nic(<><rect width="18" height="18" x="3" y="4" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" /></>)
  : to.startsWith("/teacher/photos") ? nic(<><rect width="18" height="18" x="3" y="3" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21" /></>)
  : to.startsWith("/teacher/notes") ? nic(<><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></>)
  : nic(<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" />);
/* 12/24 QA: "새 카드가 왔어요"만 줄줄이 떠서 무슨 일인지 몰랐다. 어느 아이·무슨 종류·보호자 글 첫 줄을 같이 보인다(폰 푸시 글은 그대로 고정) */
const about = (n: Notification) => {
  const shown = `${n.title} ${n.body ?? ""}`;
  return [n.child_name && !shown.includes(n.child_name) && n.child_name, n.request_type && TYPE_LABEL[n.request_type], n.request_title && `“${n.request_title}”`].filter(Boolean).join(" · ");
};
export function NotificationsV2() {
  const q = useNotifications();
  const [unavailable, setUnavailable] = useState(false);
  const read = useReadNotification();
  const nav = useNavigate();
  const items = q.data?.items ?? [];
  const unread = items.filter((i) => !i.read_at).length;
  const days = [...new Set(items.map((i) => kstDay(i.deliver_after)))].sort().reverse();
  const open = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    const to = notificationPath(n);
    setUnavailable(!to);
    if (to) nav(to);
  };
  usePushOpen(q, open);
  return (
    <>
      <Head title="알림" sub={q.isSuccess ? (unread ? `${unread}개 안 읽음` : items.length ? "모두 읽었어요" : undefined) : undefined} back="홈" to="/teacher/home" right={<Link to="/teacher/notify-settings" className="txtbtn" style={{ color: "var(--blue)", fontWeight: 600, fontSize: 14 }}>알림 미루는 시간</Link>} />
      <main className="main">
        {unavailable && <p role="alert">지워졌거나 지금은 볼 수 없는 내용이에요.</p>}
        {q.isError && <LoadFail title="알림을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !items.length && <OnState title="아직 받은 알림이 없어요" />}
        {/* 날짜별로 묶고, 안 읽은 것은 굵은 제목과 오른쪽 파란 점으로(12/25 두 화면 통일) */}
        {days.map((d) => (
          <Group key={d} title={dayWord(`${d}T00:00:00+09:00`)}>
            <section className="card rlist">
              {items.filter((i) => kstDay(i.deliver_after) === d).map((i) => (
                  <button key={i.id} type="button" className="rrow" onClick={() => open(i)}>
                    <span className="nic">{noteIcon(notificationPath(i) ?? "")}</span>
                    <span className="rmain"><b className={`wrap${i.read_at ? " light" : ""}`}>{i.title}</b><span className="rst wrap num">{[about(i), kstHm(i.deliver_after), i.body].filter(Boolean).join(" · ")}</span></span>
                    {!i.read_at && <span className="ndot" role="img" aria-label="안 읽음" />}
                  </button>
              ))}
            </section>
          </Group>
        ))}
        <p className="cap">퇴근 뒤에는 아이 안전 알림만 바로 와요.</p>
      </main>
    </>
  );
}
