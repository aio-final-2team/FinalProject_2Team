/* 학부모 v2 화면이 같이 쓰는 데이터. 새 API 없이 지금 팀 API만 묶는다(12/22). */
import { useQuery, type QueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { useMyRequests, useRequest, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import type { DailyNote, Child } from "@/domain/notes";
import { childBus } from "@/api/bus";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { endOf, homeCardUntil } from "./consultTime";
import buddyUrl from "@/assets/brand/motion/buddy-ring.svg?url";

export const BUDDY = buddyUrl;
type Me = { user: { display_name: string }; children: Child[] };

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me") });

/** 그날 받은 알림장(보낸 것만 온다) */
export const notesOn = (date: string) => ({
  queryKey: ["parent-notes", date],
  queryFn: () => api<{ items: DailyNote[] }>(`/api/v1/daily-notes?date=${date}&size=20`).then((r) => r.items.filter((n) => n.sent_at)),
});
export const useNotesOn = (date: string, enabled = true) => useQuery({ ...notesOn(date), enabled });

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
const PICK = "yuchion.p2.child";
export function useChild() {
  const me = useMe();
  const today = useNotesOn(kstDate(0));
  const [picked, setPicked] = useState<string | null>(() => { try { return sessionStorage.getItem(PICK); } catch { return null; } });
  const kids = me.data?.children ?? [];
  const child = kids.find((k) => k.id === picked) ?? kids.find((k) => today.data?.some((n) => n.child_id === k.id)) ?? kids[0];
  const note = today.data?.find((n) => n.child_id === child?.id);
  const pick = (id: string) => { setPicked(id); try { sessionStorage.setItem(PICK, id); } catch { /* 무시 */ } };
  return { me, today, kids, child, note, pick };
}

/** 버스는 운행 중일 때만 쓴다. 기능이 꺼진 빌드에서는 묻지 않는다 */
export function useBus(childId?: string) {
  return useQuery({
    queryKey: ["parent-bus", childId],
    queryFn: () => childBus(childId!),
    enabled: SHOW_OPTIONAL_FEATURES && !!childId,
    refetchInterval: 30_000,
    retry: false,
  });
}

export const hm = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : "");
export const md = (date: string) => { const [, m, d] = date.split("-").map(Number); return `${m}월 ${d}일`; };
/** 받침이 있으면 '으로', 없거나 ㄹ이면 '로'. 끝의 괄호는 빼고 본다 */
export const ro = (w: string) => { const s = w.replace(/\s*\([^)]*\)$/, ""); const c = s.charCodeAt(s.length - 1) - 0xac00; return c >= 0 && c % 28 !== 0 && c % 28 !== 8 ? "으로" : "로"; };
export const isOpen = (r: RequestSummary) => r.status !== "completed" && r.status !== "rejected";
/** 오늘이면 시각만, 아니면 날짜와 시각 */
export const when = (iso: string) => (kstDay(iso) === kstDate(0) ? `오늘 ${hm(iso)}` : kstDay(iso) === kstDate(-1) ? `어제 ${hm(iso)}` : `${md(kstDay(iso))} ${hm(iso)}`);

export function useTodayRequests() {
  const reqs = useMyRequests();
  const items = reqs.data?.items ?? [];
  const today = kstDate(0);
  return {
    reqs,
    items,
    /* 지금 보호자가 할 일이 있는 요청: 서버가 next_action(보호자용 문구)을 준 열린 요청 */
    actNow: items.filter((r) => isOpen(r) && !!r.next_action),
    open: items.filter(isOpen),
    doneToday: items.filter((r) => !isOpen(r) && kstDay(r.updated_at) === today),
    consult: items.find((r) => r.type === "consultation" && r.status === "sent_or_booked"),
  };
}

/** 확정된 상담이 오늘이고 아직 끝나지 않았으면 시간과 남은 분. grace면 화상은 서버가 입장을 받는 끝+30분까지 남기고 `ended`로 끝난 뒤인지 알려 준다(홈 카드용) */
export function useTodayBooking(id?: string, grace = false) {
  const d = useRequest(id);
  const b = d.data?.consultation?.booking;
  if (!b || kstDay(b.period.start) !== kstDate(0) || (grace ? homeCardUntil(b) : new Date(b.period.end).getTime()) < Date.now()) return null;
  return { booking: b, left: Math.round((new Date(b.period.start).getTime() - Date.now()) / 60000), ended: grace && endOf(b) < Date.now(), requestId: id!, title: d.data?.request.title ?? null };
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
