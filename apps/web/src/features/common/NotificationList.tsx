import { useState } from "react";
import { notificationPath } from "@/domain/notificationTarget";
import { notificationTag } from "@/components/NotificationRow";
import { todayKST } from "@/domain/notes";
import { ScreenTop } from "@/components/ScreenTop";
import { Link, useNavigate } from "react-router";
import { QueryState, StaleBanner } from "@/components/QueryState";
import { useAllCards } from "@/api/cards";
import { usePushOpen } from "@/app/usePushOpen";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { SymbolMark } from "@/components/Brand";
import { TYPE_LABEL } from "@/domain/status";
import { failedPhotoPath } from "@/features/notes/photos/photoDate";

/** 교직원 알림 목록 (API 11). 카드·알림장 알림을 누르면 해당 화면으로 간다 */
export function TeacherNotifications({ role = "teacher" }: { role?: "teacher" | "director" }) {
  const nav = useNavigate();
  const [unavailable, setUnavailable] = useState(false);
  const list = useNotifications();
  const read = useReadNotification();
  const allCards = useAllCards();
  /* 알림에는 내용이 없어(title만) 요청 ID로 카드를 찾아 무슨 일인지 한 줄로 보여 준다 */
  const cardOf = (n: Notification) => (n.request_id ? allCards.find((c) => c.requestId === n.request_id) : undefined);
  const items = list.data?.items ?? [];
  const back = role === "teacher" ? "/teacher/home" : "/director/overview";

  /* 종류별로 가는 곳: 돌봄 요청·학부모 취소는 귀가·투약, 알림장은 알림장, 그 밖의 카드 알림은 요청 ID로 카드를 찾는다(상태가 달라도 찾는다) */
  const open = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    setUnavailable(false);
    if (n.target) {
      const to = notificationPath(n, role);
      if (to) nav(to); else setUnavailable(true);
      return;
    }
    if (n.kind === "class_photo_failed") {
      if (role === "teacher") nav(failedPhotoPath(n));
      return;
    }
    if (n.kind === "care_requested" || n.kind === "cancelled") nav(role === "teacher" ? "/teacher/care" : "/director/care");
    else if (n.kind === "feed_comment" && n.subject_id) nav(`/${role}/feed?post=${n.subject_id}`);
    else if (n.subject_type === "daily_note") nav("/teacher/notes?tab=notes");
    else if (n.subject_type === "card" && n.subject_id) nav(`/${role}/inbox/${n.subject_id}`);
    else {
      const card = n.request_id ? allCards.find((c) => c.requestId === n.request_id) : undefined;
      nav(card ? `/${role}/inbox/${card.id}` : `/${role}/inbox`);
    }
  };

  usePushOpen(list, open);
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: back, label: role === "teacher" ? "홈" : "현황" }} title="알림" sub={list.data ? `${items.filter((n) => !n.read_at).length}개 안 읽음` : " "} right={role === "teacher" ? <Link to="/teacher/notify-settings" className="inline-flex h-9 items-center rounded-md px-2.5 text-footnote font-semibold text-accent-ink active:scale-[.97]">알림 받는 시간</Link> : undefined} />
      <StaleBanner queries={[list]} />
      {unavailable && <p role="alert" className="my-4 text-callout">지워졌거나 지금은 볼 수 없는 내용이에요.</p>}
      <div className="mb-4" />
      {list.isLoading || (list.isError && list.data === undefined) ? (
        <QueryState queries={[list]} errorTitle="알림을 불러오지 못했어요">{null}</QueryState>
      ) : !items.length ? (
        <div className="grid justify-items-center gap-2 py-12 text-center">
          <SymbolMark className="size-16" />
          <b className="text-headline">새 알림이 없어요</b>
          <p className="text-callout text-ink2">퇴근 뒤에는 아이 안전 알림만 바로 와요.</p>
        </div>
      ) : (
        <>
          {/* 12/02 시안: 오늘 / 지난 알림으로 나누고 안 읽은 것이 위로(1A). 한 줄은 무슨 일이 먼저: 종류는 작은 칩, 큰 글씨는 요청 제목(2A) */}
          {[
            { title: "오늘", rows: items.filter((n) => dayOf(n) === todayKST()) },
            { title: "지난 알림", rows: items.filter((n) => dayOf(n) !== todayKST()) },
          ].map((g) =>
            g.rows.length ? (
              <section key={g.title} className="mb-5" aria-label={g.title}>
                <div className="mb-2 flex items-baseline justify-between px-1">
                  <h2 className="text-headline font-bold">{g.title}</h2>
                  <span className="text-caption font-semibold text-ink2">{g.rows.length}개</span>
                </div>
                <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
                  {[...g.rows].sort((a, b) => Number(!!a.read_at) - Number(!!b.read_at)).map((n) => {
                    const c = cardOf(n);
                    const tag = notificationTag(n, c ? TYPE_LABEL[c.type] : undefined);
                    const urgent = n.kind === "urgent_complaint";
                    return (
                      <li key={n.id} className="[&+&]:border-t [&+&]:border-sep">
                        <button type="button" onClick={() => open(n)} className="flex w-full items-start gap-2.5 px-3.5 py-3 text-left active:bg-fill">
                          <span className={`mt-2 size-1.5 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-accent"}`} aria-label={n.read_at ? undefined : "안 읽음"} />
                          <span className="min-w-0 flex-1">
                            {tag && <span className={`inline-flex h-5 items-center rounded-full px-2 text-caption font-bold ${urgent ? "bg-[color-mix(in_oklab,var(--danger)_14%,transparent)] text-danger" : "bg-fill text-ink2"}`}>{tag}</span>}
                            <b className={`mt-1 block text-callout ${n.read_at ? "font-medium text-ink2" : "font-semibold"}`}>{c ? c.title : n.title}</b>
                            {(c || n.body) && <span className="block truncate text-footnote text-ink2">{c ? [TYPE_LABEL[c.type], c.childName].filter(Boolean).join(" · ") : n.body ?? ""}</span>}
                          </span>
                          <time className="shrink-0 text-caption tabular-nums text-ink2">{timeOf(n)}</time>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ) : null,
          )}
        </>
      )}
    </div>
  );
}

/** 알림이 실제로 도착한 날(KST). 알림 받는 시간 설정으로 미뤄진 알림은 미뤄진 시각 기준이다 */
const dayOf = (n: Notification) => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(n.deliver_after));
const timeOf = (n: Notification) => {
  const hm = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(n.deliver_after));
  if (dayOf(n) === todayKST()) return hm;
  const d = dayOf(n);
  return `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))} ${hm}`;
};
