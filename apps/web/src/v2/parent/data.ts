import { busPollInterval } from "@/api/bus";
/* 학부모 v2 화면이 같이 쓰는 데이터. 새 API 없이 지금 팀 API만 묶는다(12/22). */
import { useQueries, useQuery, type QueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";
import { api } from "@/api/client";
import { useMyRequests, useRequest, type RequestDetail, type RequestSummary } from "@/api/requests";
import { calendarQuery, kstDate, kstDay, type CalendarOut } from "@/api/staff";
import { useKstToday } from "@/lib/kstToday";
import { clearPick, readPick, savePick, subPick } from "@/lib/parentChildPick";
import type { DailyNote, Child } from "@/domain/notes";
import { childBus } from "@/api/bus";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { endOf, homeCardUntil } from "./consultTime";
import buddyUrl from "@/assets/brand/motion/buddy-ring.svg?url";

export { clearPick };

export const BUDDY = buddyUrl;
type Me = { user: { display_name: string }; children: Child[] };

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me") });

/** 그날 받은 알림장(보낸 것만 온다) */
export const notesOn = (date: string) => ({
  queryKey: ["parent-notes", date],
  queryFn: () => api<{ items: DailyNote[] }>(`/api/v1/daily-notes?date=${date}&size=20`).then((r) => r.items.filter((n) => n.sent_at)),
});
export const NOTE_POLL_MS = 15_000;
/** 주말(토·일)인지 확인한다 */
export function isKstWeekend(date: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return false;
  const dow = new Date(`${date}T12:00:00Z`).getUTCDay();
  return dow === 0 || dow === 6;
}
/** 오늘 알림장이 아직 안 온 아이가 남아 있는 동안만 새로 읽는다. 지난 날·쉬는 날·전원 도착 뒤에는 멈춘다. */
export function notePollInterval(
  date: string,
  childIds: readonly string[],
  notes?: readonly Pick<DailyNote, "child_id">[],
  today = kstDate(0),
  closed = false,
): number | false {
  if (!date || date !== today || childIds.length === 0 || closed || isKstWeekend(date)) return false;
  if (!notes) return NOTE_POLL_MS;
  return childIds.every((id) => notes.some((n) => n.child_id === id)) ? false : NOTE_POLL_MS;
}

export const useNotesOn = (
  date: string,
  enabled = true,
  watchChildIds?: readonly string[] | false,
  today = kstDate(0),
) => {
  const watching = !!watchChildIds && watchChildIds.length > 0 && enabled && date === today;
  const closed = useQuery({
    ...calendarQuery(date, date),
    enabled: watching && !isKstWeekend(date),
    refetchInterval: false,
    staleTime: 5 * 60_000,
    select: (r: CalendarOut) => r.closed_days.includes(date),
  }).data ?? false;
  return useQuery({
    ...notesOn(date),
    enabled,
    refetchOnMount: watchChildIds ? ("always" as const) : undefined,
    refetchOnWindowFocus: watchChildIds ? ("always" as const) : undefined,
    refetchInterval: watchChildIds
      ? (q) => notePollInterval(date, watchChildIds, q.state.data, undefined, closed)
      : false,
  });
};

/** 알림이 가리키는 알림장 찾기. 고쳐진 알림장은 며칠 전 것일 수 있어 알림이 온 날부터 두 주 앞까지 거슬러 본다. 못 찾거나 끊기면 null */
export async function findNote(qc: QueryClient, id: string, from: string): Promise<DailyNote | null> {
  const start = Date.parse(`${from}T12:00:00+09:00`);
  try {
    for (let back = 0; back <= 14; back++) {
      const hit = (await qc.fetchQuery(notesOn(kstDay(new Date(start - back * 86_400_000).toISOString())))).find((n) => n.id === id);
      if (hit) return hit;
    }
  } catch { /* 아래에서 알림이 온 날로 연다 */ }
  return null;
}

/** 다자녀: 고른 아이 → 오늘 알림장이 온 아이 → 첫째. 고른 아이는 화면을 옮겨도 남는다 */
export function resolveChild(
  kids: readonly Child[],
  picked: string | null,
  notes?: readonly Pick<DailyNote, "child_id">[],
): Child | undefined {
  return kids.find((k) => k.id === picked)
    ?? kids.find((k) => notes?.some((n) => n.child_id === k.id))
    ?? kids[0];
}

export function useChild(refreshNotes = false) {
  const me = useMe();
  const kids = me.data?.children ?? [];
  const day = useKstToday();
  const today = useNotesOn(day, true, refreshNotes ? kids.map((k) => k.id) : false, day);
  const picked = useSyncExternalStore(subPick, readPick);

  const child = resolveChild(kids, picked, today.data);
  const hasPicked = !!picked && kids.some((k) => k.id === picked);
  /* 처음 보여 줄 아이가 정해지면(오늘 알림장 응답 이후) 세션에 고정해 뒤늦은 도착으로 바뀌지 않게 한다 */
  useEffect(() => {
    if (child && !hasPicked && today.data !== undefined) savePick(child.id);
  }, [child?.id, hasPicked, today.data !== undefined]);

  const note = today.data?.find((n) => n.child_id === child?.id);
  return { me, today, kids, child, note, pick: savePick };
}

/** 버스는 운행 중일 때만 쓴다. 기능이 꺼진 빌드에서는 묻지 않는다 */
export function useBus(childId?: string) {
  return useQuery({
    queryKey: ["parent-bus", childId],
    queryFn: () => childBus(childId!),
    enabled: SHOW_OPTIONAL_FEATURES && !!childId,
    refetchInterval: busPollInterval,
    retry: false,
  });
}

export const hm = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }) : "");
export const md = (date: string) => { const [, m, d] = date.split("-").map(Number); return `${m}월 ${d}일`; };
export { ro } from "@/domain/wording";
export const isOpen = (r: RequestSummary) => r.status !== "completed" && r.status !== "rejected";
/** 오늘이면 시각만, 아니면 날짜와 시각 */
export const when = (iso: string) => (kstDay(iso) === kstDate(0) ? `오늘 ${hm(iso)}` : kstDay(iso) === kstDate(-1) ? `어제 ${hm(iso)}` : `${md(kstDay(iso))} ${hm(iso)}`);

/** 상담(consult)은 온 가족 것에서 고른다. 아이 하나의 칸에 쓸 때는 childId를 줘 형제의 상담을 뺀다 */
export function useTodayRequests(childId?: string) {
  const reqs = useMyRequests();
  const items = reqs.data?.items ?? [];
  const today = useKstToday();
  const booked = items.filter((r) => r.type === "consultation" && r.status === "sent_or_booked" && (!childId || !r.child_id || r.child_id === childId)).sort((a, b) => (a.consult_start ?? "9").localeCompare(b.consult_start ?? "9"));
  return {
    reqs,
    items,
    /* 지금 보호자가 할 일이 있는 요청: 서버가 next_action(보호자용 문구)을 준 열린 요청 */
    actNow: items.filter((r) => isOpen(r) && !!r.next_action),
    open: items.filter(isOpen),
    doneToday: items.filter((r) => !isOpen(r) && kstDay(r.updated_at) === today),
    /* 확정된 상담이 여럿이면 오늘 것부터(서버 consult_start). 가장 최근에 신청한 것이 오늘 상담을 가리지 않게(12/28 서버값 대조) */
    consult: booked.find((r) => r.consult_start && kstDay(r.consult_start) === today && Date.parse(r.consult_start) > Date.now()) ?? booked.find((r) => r.consult_start && kstDay(r.consult_start) === today) ?? booked[0],
  };
}

/** 확정된 상담이 오늘이고 아직 끝나지 않았으면 시간과 남은 분. grace면 화상은 서버가 입장을 받는 끝+30분까지 남기고 `ended`로 끝난 뒤인지 알려 준다(홈 카드용) */
export function useTodayBooking(id?: string, grace = false) {
  const d = useRequest(id);
  const today = useKstToday();
  const b = d.data?.consultation?.booking;
  if (!b || kstDay(b.period.start) !== today || (grace ? homeCardUntil(b) : endOf(b)) < Date.now()) return null;
  return { booking: b, left: Math.round((new Date(b.period.start).getTime() - Date.now()) / 60000), ended: grace && endOf(b) < Date.now(), requestId: id!, title: d.data?.request.title ?? null, childName: d.data?.request.child_name };
}

/** 확정된 상담의 시각(12/25). 목록의 updated_at은 처리한 때라 상담 날짜로 쓰지 않는다.
    서버 목록이 consult_start를 주면 그것을 쓰고, 없거나 이미 시작한 상담만 상세를 읽는다(끝났는지는 상세의 끝 시각으로 안다). */
export const consultStart = (r: RequestSummary) => (r as RequestSummary & { consult_start?: string | null }).consult_start ?? null;
export function useBookedConsults(items: RequestSummary[]) {
  const sent = items.filter((r) => r.type === "consultation" && r.status === "sent_or_booked" && !r.next_action);
  const det = useQueries({ queries: sent.map((r) => { const at = consultStart(r); return { queryKey: ["request", r.id], queryFn: () => api<RequestDetail>(`/api/v1/requests/${r.id}`), staleTime: 30_000, enabled: !at || Date.parse(at) <= Date.now() }; }) });
  const m = new Map(sent.map((r, i) => {
    const at = consultStart(r);
    const b = det[i]?.data?.consultation?.booking;
    const over = b ? homeCardUntil(b) < Date.now() : !!at && Date.parse(at) + 60 * 60_000 < Date.now();
    return [r.id, { start: b?.period.start ?? at, over }] as const;
  }));
  const start = (id: string) => m.get(id)?.start ?? null;
  return {
    start,
    /** 확정됐고 아직 끝나지 않은 상담, 가까운 순. 시각을 못 읽었으면 맨 뒤 */
    coming: sent.filter((r) => !m.get(r.id)?.over).sort((a, b) => (start(a.id) ?? "9").localeCompare(start(b.id) ?? "9")),
    isOver: (id: string) => !!m.get(id)?.over,
    loading: det.some((d) => d.isLoading),
  };
}

export const noteItem = (note: DailyNote | undefined, key: string) => note?.content.items.find((i) => i.key === key)?.value?.trim() || "";

/** 그날 급식 참고 사진(학부모도 볼 수 있다). 없으면 null */
export type MealPhoto = { meal_date: string; main_dish: string | null; file_url: string };
export const useMealPhoto = (date?: string) =>
  useQuery({
    queryKey: ["meal-photo", date],
    enabled: !!date,
    staleTime: 10 * 60_000,
    queryFn: () => api<{ items: MealPhoto[] }>(`/api/v1/meal-photos?from=${date}&to=${date}`).then((r) => r.items.find((i) => i.meal_date === date) ?? null),
  });
