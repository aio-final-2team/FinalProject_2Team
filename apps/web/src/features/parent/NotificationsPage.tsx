import { useNavigate } from "react-router";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { useMyRequests } from "@/api/requests";
import { Buddy } from "@/components/Brand";
import { Icon } from "@/components/Icon";
import { KIND_ICON } from "@/components/NotificationRow";
import { ScreenTop } from "@/components/ScreenTop";
import { QueryState } from "@/components/QueryState";
import { todayKST } from "@/domain/notes";
import { term } from "@/domain/wording";

/**
 * 학부모 알림 (API 11). 선생님 알림과 같은 모양: 오늘·지난 알림으로 나누고 안 읽은 것이 위(12/03 시안 A).
 * 무슨 알림인지 회색 이름표로 먼저 보여 준다: 알림장 · 요청 · 투약·하원 · 버스. 원 소식 새 글 알림은 서버에 없다.
 */
export function NotificationsPage() {
  const nav = useNavigate();
  const list = useNotifications();
  const read = useReadNotification();
  const requests = useMyRequests();
  const items = list.data?.items ?? [];
  const typeOf = (n: Notification) => (n.request_id ? requests.data?.items.find((r) => r.id === n.request_id)?.type : undefined);
  /* 알림 제목은 '처리 완료'처럼 짧아서, 어느 요청인지 요청 제목을 아래 줄에 붙인다 */
  const titleOf = (n: Notification) => (n.request_id ? requests.data?.items.find((r) => r.id === n.request_id)?.title ?? undefined : undefined);
  const tagOf = (n: Notification) => {
    if (n.subject_type === "daily_note" || n.kind === "note_sent" || n.kind === "note_corrected") return "알림장";
    if (n.kind === "bus_arriving") return "버스";
    const t = typeOf(n);
    if (n.kind.startsWith("care_") || t === "medication" || t === "pickup") return "투약·하원";
    return n.request_id ? "요청" : undefined;
  };

  const open = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    if (n.subject_type === "daily_note") nav("/parent/home");
    else if (n.kind === "bus_arriving") nav("/parent/bus");
    else if (n.request_id) nav(`/parent/requests/${n.request_id}`);
  };

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-8">
      <ScreenTop audience="parent" back={{ to: "/parent/home", label: "홈" }} title="알림" sub={list.data ? `${items.filter((n) => !n.read_at).length}개 안 읽음` : " "} />
      <div className="mb-4" />
      <QueryState queries={[list]} skeleton={3} errorTitle="알림을 불러오지 못했어요">
      {!items.length ? (
        <div className="grid justify-items-center gap-2 py-12 text-center">
          <Buddy face="waiting" className="size-20" />
          <b className="text-headline">새 알림이 없어요</b>
        </div>
      ) : (
        [
          { title: "오늘", rows: items.filter((n) => dayOf(n) === todayKST()) },
          { title: "지난 알림", rows: items.filter((n) => dayOf(n) !== todayKST()) },
        ].map((g) => g.rows.length ? (
          <section key={g.title} className="mb-5" aria-label={g.title}>
            <div className="mb-2 flex items-baseline justify-between px-1">
              <h2 className="text-headline font-bold">{g.title}</h2>
              <span className="text-caption font-semibold text-ink2">{g.rows.length}개</span>
            </div>
            <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
              {[...g.rows].sort((a, b) => Number(!!a.read_at) - Number(!!b.read_at)).map((n) => {
                const tag = tagOf(n);
                return (
                  <li key={n.id} className="[&+&]:border-t [&+&]:border-sep">
                    <button type="button" onClick={() => open(n)} className="flex w-full items-start gap-2.5 px-3.5 py-3 text-left active:bg-fill">
                      <span className={`mt-3 size-1.5 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-accent"}`} aria-label={n.read_at ? undefined : "안 읽음"} />
                      <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-md bg-fill text-ink"><Icon name={n.kind === "bus_arriving" ? "bus" : KIND_ICON[n.kind] ?? "inbox"} className="size-[18px]" /></span>
                      <span className="min-w-0 flex-1">
                        {tag && <span className="inline-flex h-5 items-center rounded-sm bg-fill px-1.5 text-caption font-bold text-ink2">{tag}</span>}
                        <b className={`mt-1 block text-callout ${n.read_at ? "font-medium text-ink2" : "font-semibold"}`}>{term(n.title)}</b>
                        {(titleOf(n) || n.body) && <span className={`block text-footnote text-ink2 ${n.kind === "care_undone" ? "whitespace-pre-line break-words" : "truncate"}`}>{[titleOf(n), n.body && term(n.body)].filter(Boolean).join(" · ")}</span>}
                      </span>
                      <time className="shrink-0 text-caption tabular-nums text-ink2">{timeOf(n)}</time>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null)
      )}
      </QueryState>
    </div>
  );
}

/** 알림이 실제로 도착한 날(KST) */
const dayOf = (n: Notification) => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(n.deliver_after));
const timeOf = (n: Notification) => {
  const hm = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(n.deliver_after));
  if (dayOf(n) === todayKST()) return hm;
  const d = dayOf(n);
  return `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
};
