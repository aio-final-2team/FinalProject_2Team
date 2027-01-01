import { useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { dayKST } from "@/domain/datetime";
import type { RequestIntent } from "@/domain/status";
import type { PickupCheckRecord } from "@/features/care/pickupCheck";
import type { PickupNotice } from "./care";
import type { Relation } from "./account";
import { ApiError, api, uuid } from "./client";
import { useLiveStream } from "./stream";

/** 학부모 요청 (API 3·4·5·7, 3.1·3.2·3.9·3.10) */
export type { RequestType } from "@/domain/status";
import type { RequestType } from "@/domain/status";
/** 투약·귀가 구조화 입력 (문서 3.27). 빠진 칸은 막지 않고 선생님이 다시 물어본다 */
export type PickupMethod = "person" | "bus";
export type CareInput = { medication_name?: string; medication_dose?: string; medication_time?: string; pickup_method?: PickupMethod; pickup_name?: string; pickup_relation?: string; pickup_guardian_id?: string; pickup_time?: string };

/** 등록된 인계자 목록 (API 34): 그 아이에 연결된 보호자 계정과 아이와의 관계. 연락처는 오지 않는다 */
export type PickupGuardian = { id: string; display_name: string; relation?: Relation };
export const usePickupGuardians = (childId?: string) =>
  useQuery({ queryKey: ["pickup-guardians", childId], enabled: !!childId, queryFn: () => api<{ items: PickupGuardian[] }>(`/api/v1/children/${childId}/pickup-guardians`).then((r) => r.items) });
export type CareView = Omit<CareInput, "pickup_time" | "pickup_method"> & { pickup_method?: PickupMethod | null; bus_assigned?: boolean | null; bus_unconfirmed?: boolean; bus_route_name?: string | null; bus_stop_name?: string | null; pickup_time?: string | null; pickup_notice?: PickupNotice | null; version: number; unregistered_pickup: boolean; pickup_recheck?: boolean; missing_fields: string[]; confirmed_at: string | null; completed_at: string | null; actual_time?: string | null; actual_at?: string | null; result_line?: string | null; care_date?: string | null; date_unclear?: boolean; pickup_checks?: Omit<PickupCheckRecord, "by">[]; undone?: { reason_text: string; at: string; actual_time?: string | null; actual_at?: string | null } | null };
export type RequestSummary = {
  assignee_role?: "teacher" | "director" | null;
  id: string;
  type: string;
  title: string | null;
  status: string;
  status_label: string;
  is_closed?: boolean;
  reply_done?: boolean;
  resolution?: "cancelled" | "rejected";
  updated_at: string;
  next_action: string | null;
  hold_until: string | null;
  /** 보낸 때와 확정된 상담의 시작 시각(묻고 전하기가 기간으로 찾을 때) */
  created_at?: string | null;
  consult_start?: string | null;
  consult_mode?: "in_person" | "video" | null;
  /** 어느 아이의 요청인지(12/24 추가). 아이가 둘 이상인 가정에서 나눠 보여요 */
  child_id?: string | null;
  child_name?: string | null;
  /** 투약·하원을 할 날 YYYY-MM-DD(KST). 다른 요청은 null */
  care_date?: string | null;
  /** 형제 부탁에서 함께 복사해 만든 돌봄 요청의 원래 요청 ID */
  copied_from?: string | null;
  /** 급한 글로 읽었는지(12/30) */
  urgent?: boolean;
};
/** 상담 후보 시간. status: proposed(제안) · chosen_by_parent(학부모가 고름) · booked(확정) · discarded(충돌로 버림) */
export type Slot = { id: number; period: { start: string; end: string }; room: string; status: string };
/** 상담을 취소하거나 다시 잡은 기록(오래된 순) */
export type Cancellation = { id: number; period: { start: string; end: string }; reason: string; cancelled_by: "teacher" | "parent"; cancelled_at: string; rescheduled: boolean };
export type RequestDetail = {
  request: RequestSummary & { body?: string; missing_fields: string[]; parent_confirmed_at: string | null; created_at: string };
  messages: { id: number; scope_notice_kind?: string; sender_label?: string | null; sender_type: "user" | "agent" | "system"; sender_role?: "parent" | "teacher" | "director" | null; body: string; created_at: string }[];
  timeline: { label: string; at: string; stage?: "received" | "review" | "answered" | "closed" | null }[];
  /** 돌봄 메모 확인 대기(서버 #377). 서버가 아직 안 주면 없다 */
  memory_candidates?: {
    id: number; child_id?: string | null; child_name: string; content: string;
    category?: string | null; items?: string[] | null; existing_items?: string[] | null;
    removed_items?: string[] | null; clear_allergy?: boolean;
  }[];
  /** 알레르기 누락·애매한 표현 등으로 자동 저장을 멈췄을 때 보호자 확인 안내 */
  allergy_check?: {
    child_id: string; child_name: string;
    reason: "silent_drop" | "ambiguous" | "other_child" | "invalid_items" | "unmatched_remove";
    message: string; existing_items: string[]; dropped_items: string[]; ambiguous_items: string[];
  } | null;
  consultation?: { slots: Slot[]; chosen_slots?: Slot[]; booking: { id: string; room: string; period: { start: string; end: string }; mode?: "in_person" | "video"; expected_end_at?: string | null } | null; cancellations?: Cancellation[]; /** 바란 때에 빈 시간이 없어 다른 때만 왔다 */ off_wish?: boolean;
    requested_mode?: "in_person" | "video" | null; open_hours?: { opens: string; closes: string } | null; /** 바란 때가 모두 원이 상담하는 시간 밖이다 */ outside_hours?: boolean;
    /** 선생님께 여쭤보고 답을 기다린다 */ asked_teacher?: boolean; /** 고를 시간이 없을 때 묻는 말 */ question?: string | null; /** '맞는 시간이 없어요'로 내가 알린 때 */ wishes?: { text: string; at: string }[] } | null;
  sources?: { document_title: string; location: string | null; effective_from: string | null }[];
  rejection?: { reason_code: string; reason_text: string } | null;
  /** 투약·귀가 요청일 때만 있다 */
  care?: CareView | null;
  /** 이어진 다른 요청. split=이 글에서 따로 접수한 부탁·질문, day=여러 날 부탁의 다른 날 */
  linked?: LinkedRequest[];
};
export type LinkedRequest = { id: string; type: string; status: string; care_date?: string | null; why: "split" | "day" | "med"; title?: string | null; message_id?: number | null };

/** 지금 교직원이 처리할 차례가 아니라 기다리는 중인 상태(GET /requests 교직원 목록) */
export type WaitingState = "choosing_slots" | "waiting_parent" | "director_review" | "on_hold" | "assigning" | "preparing_slots" | "other_teacher";
/** 교직원 요청 목록 항목(API GET /requests, 교직원). 서버가 아직 열지 않았으면 빈 목록이다 */
export type StaffRequest = RequestSummary & { child_id: string | null; child_name: string | null; requester_name: string | null; answered_by: "agent" | "staff" | null; classroom_id: string | null; intent?: RequestIntent | null; waiting_state?: WaitingState | null; waiting_card_id?: string | null };
/** AI가 카드 없이 바로 답하고 끝낸 요청을 교사(우리 반)·원장(원 전체)이 읽는다 */
export const useAiAnswered = (enabled: boolean) =>
  useQuery({
    queryKey: ["ai-answered"],
    enabled,
    retry: false,
    queryFn: async (): Promise<StaffRequest[]> => {
      try {
        return (await api<{ items: StaffRequest[] }>("/api/v1/requests?answered_by=agent&size=50")).items;
      } catch (e) {
        if (e instanceof ApiError && (e.status === 403 || e.status === 422)) return [];
        throw e;
      }
    },
  });

/** 상담 예상 종료 기록 (API 37). 그 반 예약 담임만, 상담이 시작된 뒤에만 */
export type DelayResult = { booking: { id: string; period: { start: string; end: string }; status: string; expected_end_at: string | null }; affected_bookings: number };
export function useConsultDelay(requestId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { bookingId: string; expectedEndAt: string }) => api<DelayResult>(`/api/v1/consultations/${v.bookingId}/delay`, { method: "POST", body: JSON.stringify({ expected_end_at: v.expectedEndAt }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", requestId] }),
  });
}

export { TYPE_LABEL } from "@/domain/status";

/** 서버는 요청 제목을 첫 줄 40자로 자른다. 잘린 제목이면 말줄임표를 붙여 끊긴 글처럼 보이지 않게(12/24 QA) */
export const reqTitle = (t?: string | null) => (t && t.length >= 40 ? `${t.trimEnd()}…` : t ?? null);
/* 선생님이 투약·하원을 확인하면 홈 두 칸이 새로고침 없이 바뀌게 다시 읽는다(12/24 QA, 케어 화면 기준 20초) */
export const useMyRequests = () => useQuery({ queryKey: ["my-requests"], queryFn: () => api<{ items: RequestSummary[]; total: number }>("/api/v1/requests?size=100"), refetchInterval: 20_000 });

/** live: 학부모 본인 요청 화면에서만 AI 진행 스트림(API 6, 학부모 전용)을 연다 */
export const useRequest = (id?: string, live = false) => {
  useLiveStream(live && id ? `/api/v1/requests/${id}/stream` : undefined, ["request", id]);
  return useQuery({ queryKey: ["request", id], queryFn: () => api<RequestDetail>(`/api/v1/requests/${id}`), enabled: !!id, refetchInterval: 15_000 });
};

export function useCreateRequest() {
  const qc = useQueryClient();
  /* 접수는 됐는데 응답만 끊겼을 수 있다. 실패한 뒤 같은 날 같은 내용을 다시 보내면 같은 키를 써서 한 건만 접수한다 */
  const sent = useRef({ content: "", key: "" });
  return useMutation({
    /* consult_mode: 상담 신청에서 보호자가 고른 방식(화상·대면). 선택 기능이 꺼져 있으면 보내지 않는다(서버가 화상을 422로 거절) */
    mutationFn: (b: { type: RequestType; body: string; child_id: string; previous_request_id?: string | null; consult_mode?: "in_person" | "video"; care_date?: string; care_dates?: string[]; medications?: Pick<CareInput, "medication_name" | "medication_dose" | "medication_time">[] } & CareInput) => {
      const content = JSON.stringify([dayKST(), b]);
      if (sent.current.content !== content) sent.current = { content, key: uuid() };
      return api<{ request: { id: string; status: string } }>("/api/v1/requests", {
        method: "POST",
        /* 같은 제출을 두 번 받지 않는 키(client_request_id) */
        body: JSON.stringify({ client_request_id: sent.current.key, previous_request_id: null, ...b }),
      });
    },
    onSuccess: () => {
      sent.current = { content: "", key: "" };
      return qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 전한 요청에 보태는 말. 여러 날로 접수한 투약·귀가면 아직 끝나지 않은 모든 날에 붙는다 */
export const addToSent = (id: string, body: string) => api(`/api/v1/requests/${id}/messages`, { method: "POST", body: JSON.stringify({ body, all_days: true }) });

export function usePostMessage(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: string) => api(`/api/v1/requests/${id}/messages`, { method: "POST", body: JSON.stringify({ body }) }),
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ["request", id] }),
      qc.invalidateQueries({ queryKey: ["my-requests"] }),
    ]),
  });
}

/** 민원 회신 '확인했어요' (API 9, 3.5) */
export function useConfirmRequest(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/confirm`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["request", id] });
      qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 투약·귀가 요청 취소 (API 50). 끝났거나 반려된 요청은 409 */
export function useCancelRequest(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["request", id] });
      qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 투약·귀가 입력 수정 (API 51). 고치면 선생님이 다시 확인한다 */
export function usePatchCare(id: string) {
  const qc = useQueryClient();
  return useMutation({
    /* version은 상세 care.version(입력 판). 생략한 칸은 그대로 두고 null을 보내면 비운다 */
    mutationFn: (b: { version: number } & { [K in keyof CareInput | "care_date"]?: string | null }) => api<{ care?: CareView }>(`/api/v1/requests/${id}/care`, { method: "PATCH", body: JSON.stringify(b) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["request", id] });
      qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 상담 가능한 시간 체크 (API 8, 문서 3.4). 후보 1~3개를 고르거나, 맞는 시간이 없으면 원하는 시간을 적어 후보를 다시 받는다 */
export function useChooseSlots(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { slot_ids: number[] } | { none_fit: true; preferred_times?: string; ask_teacher?: true }) => api(`/api/v1/requests/${id}/slot-choices`, { method: "POST", body: JSON.stringify(b) }),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["request", id] });
      qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 2026-11-26 09:00 → 11월 26일(목) 오전 9:00 ~ 9:30 */
export function slotLabel(p: { start: string; end: string }) {
  const a = new Date(p.start);
  const b = new Date(p.end);
  const day = a.toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", weekday: "short" });
  const t = (d: Date) => d.toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });
  return `${day} ${t(a)} ~ ${t(b)}`;
}
