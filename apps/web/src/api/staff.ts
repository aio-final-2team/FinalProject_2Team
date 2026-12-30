import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";
import { dayKST, isoKST } from "@/domain/datetime";

/** 한국 시간(KST) 기준 날짜 도우미. 서버 날짜·시간이 모두 KST라서 브라우저 시간대와 무관하게 맞춘다 */
const DAY = 86_400_000;
export const kstDate = (offsetDays = 0): string => dayKST(Date.now() + offsetDays * DAY);
const kstIso = (date: string, hm: string): string => isoKST(`${date}T${hm}`);
export const kstDay = (iso: string): string => dayKST(iso);
export const kstHm = (iso: string): string => isoKST(iso).slice(11, 16);

/** 원 일정. 기간 안의 일정을 날짜순으로 준다 */
type CalendarSource = { document_id: string; document_title: string; location: string };
export type CalendarItem = CalendarSource & {
  date: string;
  end_date: string | null;
  title: string;
  sources: CalendarSource[];
  conflict: boolean;
  conflict_dates: string[];
  confirmed: boolean; /* 선생님·원장이 확인한 일정. 학부모에겐 이것만 온다 */
  event_id: string | null;
  closed: boolean; /* 확인한 원 쉬는 날(휴원·방학) */
  occasion?: string | null; /* 행사 한 번의 번호. 자료마다 이름이 달라도 같다 */
  candidate_id?: string | null; /* 확인 전 일정의 번호 */
  conflict_group_id?: string | null; /* 아직 고르지 않은 엇갈림의 번호 */
};
/** checking은 학부모에게만 온다. 날짜가 엇갈려 원에서 확인 중인 행사라 items에는 없다 */
export type CalendarOut = { items: CalendarItem[]; closed_days: string[]; checking?: { id: string; title: string }[] };
export const calendarQuery = (from: string, to: string) => ({
  queryKey: ["calendar", from, to],
  refetchInterval: 15_000,
  refetchOnWindowFocus: "always" as const,
  queryFn: () => api<CalendarOut>(`/api/v1/calendar?from=${from}&to=${to}`),
});
export const useCalendar = (from: string, to: string) => useQuery({ ...calendarQuery(from, to), select: (r: CalendarOut) => r.items });
export const useChecking = (from: string, to: string) => useQuery({ ...calendarQuery(from, to), select: (r: CalendarOut) => r.checking ?? [] }).data ?? [];
/** 선생님·원장이 자료를 보고 일정을 확인하거나(closed=쉬는 날) 확인을 취소한다 */
/** replaces: 화면이 본 바꾸기 전 일정. 그사이 바뀌었으면 서버가 409를 준다 */
export type EventIn = { document_id: string; title: string; date: string; end_date: string | null; closed: boolean; kind?: "event" | "period"; replaces?: { event_id: string; date: string; end_date: string | null; closed: boolean } };
export function useConfirmEvent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { add: EventIn } | { remove: string }) => "add" in v
      ? api("/api/v1/calendar/events", { method: "POST", body: JSON.stringify(v.add) })
      : api(`/api/v1/calendar/events/${v.remove}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["calendar"] }),
  });
}
/** 원 쉬는 날(주말·휴원일·확인한 휴원·방학). 서버가 한 판단으로 정한다 */
export const useClosedDays = (from: string, to: string, enabled = true) => useQuery({ ...calendarQuery(from, to), enabled, select: (r: CalendarOut) => new Set(r.closed_days) });

/** 바쁜 시간(상담을 받을 수 없는 시간) 조회·등록·삭제 */
export type BusyKind = "class" | "meeting" | "duty" | "off" | "other";
export type BusyBlock = { id: number; user_id: string; start_at: string; end_at: string; kind: BusyKind };
export const BUSY_LABEL: Record<BusyKind, string> = { class: "수업", meeting: "회의", duty: "당번", off: "쉬는 날", other: "기타" };

export const useBusyBlocks = (fromDate: string, toDate: string) =>
  useQuery({
    queryKey: ["busy-blocks", fromDate, toDate],
    queryFn: () => api<{ items: BusyBlock[] }>(`/api/v1/staff/busy-blocks?from=${encodeURIComponent(kstIso(fromDate, "00:00"))}&to=${encodeURIComponent(kstIso(toDate, "23:59"))}`).then((r) => r.items),
  });

export function useCreateBusyBlock() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { date: string; start: string; end: string; kind: BusyKind }) =>
      api<BusyBlock>("/api/v1/staff/busy-blocks", { method: "POST", body: JSON.stringify({ start_at: kstIso(b.date, b.start), end_at: kstIso(b.date, b.end), kind: b.kind }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["busy-blocks"] }),
  });
}

/** 바쁜 시간 여러 날 저장. 새로 만든 날만 옛것을 지워, 중간에 안 돼도 있던 시간이 사라지지 않는다. once라 다시 눌러도 겹쳐 생기지 않는다 */
export function useSaveBusy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { start: string; end: string; kind: BusyKind; add: string[]; remove: { id: number; after: string | null }[] }) => {
      const taken: string[] = [], failed: string[] = [];
      const left: number[] = [];
      for (const date of v.add) {
        try {
          await api<BusyBlock>("/api/v1/staff/busy-blocks", { method: "POST", body: JSON.stringify({ start_at: kstIso(date, v.start), end_at: kstIso(date, v.end), kind: v.kind, once: true }) });
        } catch (e) { (e instanceof ApiError && e.code === "SLOT_TAKEN" ? taken : failed).push(date); }
      }
      for (const r of v.remove) {
        if (r.after && (taken.includes(r.after) || failed.includes(r.after))) continue;
        try { await api<void>(`/api/v1/staff/busy-blocks/${r.id}`, { method: "DELETE" }); } catch { left.push(r.id); }
      }
      return { taken, failed, left };
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["busy-blocks"] }),
  });
}

export function useDeleteBusyBlock() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<void>(`/api/v1/staff/busy-blocks/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["busy-blocks"] }),
  });
}

/** 알림 조용한 시간 (API 64·65). 두 칸 모두 HH:MM이거나 둘 다 null이다 */
export type NotificationSettings = { quiet_start: string | null; quiet_end: string | null };
export const useNotificationSettings = () => useQuery({ queryKey: ["notification-settings"], queryFn: () => api<NotificationSettings>("/api/v1/me/notification-settings") });

export function useSaveNotificationSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (s: NotificationSettings) => api<NotificationSettings>("/api/v1/me/notification-settings", { method: "PATCH", body: JSON.stringify(s) }),
    onSuccess: (s) => qc.setQueryData(["notification-settings"], s),
  });
}

/** 교직원 AI에게 묻기. 원 자료를 근거로 답하고, 근거 문서가 서로 다르면 conflict가 true다 */
export type StaffEvidence = { document_id: string; title: string; location: string; effective_date: string | null };
/** 말로 시킨 일의 확인 카드. text는 화면에 보일 글, value는 전·후를 견줄 값이다 */
export type ActionField = { key: string; label: string; text: string; value: string };
export type ActionCard = {
  kind: "event_move" | "event_add" | "event_closed" | "record_add" | "busy_add";
  title: string;
  before: ActionField[] | null;
  after: ActionField[];
  steps: { method: "POST" | "DELETE"; path: string; body: Record<string, unknown> | null }[];
  note: string | null;
};
export type StaffTask = "today" | "left" | "notes" | "consult";
export type StaffAnswer = { task_keys?: StaffTask[]; show_care_link?: boolean; display_answer?: string; context_answer?: string; context_token?: string; answer: string; evidence: StaffEvidence[]; conflict?: boolean; actions?: ActionCard[] };
export type StaffConversation = {
  recent: { question: string; answer: string; context_token?: string }[];
  pending_actions: { kind: ActionCard["kind"]; title: string; before: { key: string; text: string }[] | null; after: { key: string; text: string }[] }[];
};
export type StaffQuestion = { question: string } & Partial<StaffConversation>;
/** 카드의 걸음을 차례로 부르고, 바뀐 화면(원 일정·바쁜 시간·관찰 기록)을 새로 고친다 */
export function useRunAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (card: ActionCard) => {
      for (const step of card.steps) await api<unknown>(step.path, { method: step.method, ...(step.body ? { body: JSON.stringify(step.body) } : {}) });
    },
    onSettled: () => Promise.all(["calendar", "ask-cal", "busy-blocks", "v2-day-records"].map((key) => qc.invalidateQueries({ queryKey: [key] }))),
  });
}
/* AI가 자료를 찾아 답하느라 20초를 넘길 때가 있어서 공통 제한(20초) 대신 90초를 기다린다 */
export const useStaffAsk = () => useMutation({ mutationFn: (input: string | StaffQuestion) => api<StaffAnswer>("/api/v1/staff/ask", { method: "POST", signal: AbortSignal.timeout(90_000), body: JSON.stringify(typeof input === "string" ? { question: input } : input) }) });

/** 재배정할 선생님 목록(원장 전용). 아직 맡은 카드가 없는 선생님과 반이 없는 보조 교사도 나온다 */
export type TeacherItem = { id: string; display_name: string; classrooms: { id: string; name: string }[] };
/** 선생님 목록과 원의 모든 반. 두 훅이 한 번 받은 답을 나눠 쓴다 */
type TeachersOut = { items: TeacherItem[]; classrooms?: TeacherItem["classrooms"] };
const teachersQuery = (enabled: boolean) => ({ queryKey: ["staff", "teachers"], enabled, queryFn: () => api<TeachersOut>("/api/v1/staff/teachers"), staleTime: 60_000 });
export const useTeachers = (enabled = true) => useQuery({ ...teachersQuery(enabled), select: (r: TeachersOut) => r.items });
export const useOrgClassrooms = (enabled = true) => useQuery({ ...teachersQuery(enabled), select: (r: TeachersOut) => r.classrooms ?? [] });
