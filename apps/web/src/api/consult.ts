/* 선생님 상담·얼굴 등록 현황 API (12/22).
   상담: 목록 전용 API가 없어서 교직원 요청 목록(type=consultation)과 요청 상세의 예약(booking)을 모은다.
   방식 바꾸기 PATCH mode, 화상 입장 POST join, 녹음 POST recordings, 상담 기록 GET·PATCH note는 모두 예약 담임 본인만.
   얼굴 등록 현황: GET /classrooms/{id}/face-enrollments (태웅님 12/22 답, #570에 같이 들어감). 사진은 안 나오고 상태만. */
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";
import type { RequestDetail, StaffRequest } from "./requests";

export type Booking = { id: string; room: string; period: { start: string; end: string }; mode?: "in_person" | "video"; expected_end_at?: string | null; recording_started_at?: string | null; expected_start_at?: string | null };
export type Join = { room_url: string; provider: string; opens_at: string; closes_at: string };
/** 서버 schemas/consultation_notes.py의 ConsultationContent와 같은 모양. 정하지 않은 누가·언제는 '미정'으로 온다 */
export type NoteAction = { what: string; who: string; when: string };
export type SensitiveMention = { kind: "health" | "family" | "other"; sentence: string };
export type NoteContent = { summary: string; parent_concerns: string[]; agreed_actions: NoteAction[]; sensitive_mentions: SensitiveMention[]; follow_up_date: string | null };
export type ConsultNote = {
  id: string; booking_id: string; status: "pending" | "processing" | "draft" | "confirmed" | "failed";
  /** 요약만 실패하면 content는 비고 받아쓴 글만 온다. partly_hidden이면 AI에게 시키는 말처럼 보이는 문장을 빼고 요약했다 */
  ai_original: { transcript: string; content: NoteContent | null; partly_hidden?: boolean } | null; content: NoteContent | null; failure_reason: string | null; failure_message?: string;
  created_at: string; confirmed_at: string | null;
};

/** 상담 요청 목록 + 각 요청의 예약. 예약이 없으면 아직 시간을 정하는 중이다 */
export const useConsultRequests = (pages = 1) => {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["consult-requests", pages],
    placeholderData: keepPreviousData,
    queryFn: async () => {
    const path = "/api/v1/requests?type=consultation&size=50&sort=-updated_at";
    const load = (page: number) => qc.fetchQuery({ queryKey: ["consult-requests", "page", page], queryFn: () => api<{ items: StaffRequest[]; total: number }>(`${path}&page=${page}`), staleTime: 30_000 });
    const first = await load(1);
    const items = [...first.items];
    for (let page = 2; page <= pages && items.length < first.total; page++) {
      const next = await load(page);
      if (!next.items.length) throw new Error("상담 목록을 모두 불러오지 못했어요.");
      items.push(...next.items);
    }
    return { items, total: first.total };
    },
  });
};

export function useConsults(pages = 1) {
  const list = useConsultRequests(pages);
  const details = useQueries({
    queries: (list.data?.items ?? []).map((r) => ({ queryKey: ["request", r.id], queryFn: () => api<RequestDetail>(`/api/v1/requests/${r.id}`), staleTime: 60_000, enabled: !["rejected", "cancelled"].includes(r.status) })),
  });
  const items = (list.data?.items ?? []).map((r, i) => ({ req: r, booking: (details[i]?.data?.consultation?.booking ?? null) as Booking | null, slots: details[i]?.data?.consultation?.slots ?? [], loading: details[i]?.isLoading ?? true, failed: details[i]?.isError ?? false }));
  return { ...list, items, total: list.data?.total ?? 0, retryDetails: () => Promise.all(details.filter((q, i) => q.isError && !["rejected", "cancelled"].includes(list.data?.items[i]?.status ?? "")).map((q) => q.refetch())) };
}

export function useConsult(requestId?: string) {
  return useQuery({ queryKey: ["request", requestId], queryFn: () => api<RequestDetail>(`/api/v1/requests/${requestId}`), enabled: !!requestId });
}

export function useConsultMode(requestId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { bookingId: string; mode: "in_person" | "video" }) =>
      api<{ id: string; mode: string }>(`/api/v1/consultations/${v.bookingId}/mode`, { method: "PATCH", body: JSON.stringify({ mode: v.mode }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", requestId] }),
  });
}

/** 녹음 켜고 끄기(담임만). 켜면 서버가 보호자에게도 알리고, 예약의 recording_started_at이 켠 시각이 된다 */
/** 녹음 켜기·끄기. 끝나면 상담 자료를 새로 받아 다시 들어올 때 옛 값으로 시작하지 않게 한다(태웅 #681 재확인) */
export function useRecordingStatus(bookingId: string, requestId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (recording: boolean) => api<{ recording_started_at: string | null }>(`/api/v1/consultations/${bookingId}/recording-status`, { method: "POST", body: JSON.stringify({ recording }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: requestId ? ["request", requestId] : ["request"] }),
  });
}

export const useConsultJoin = () => useMutation({ mutationFn: (bookingId: string) => api<Join>(`/api/v1/consultations/${bookingId}/join`, { method: "POST" }) });

/** 상담 기록. 아직 녹음을 올리지 않았으면 서버가 404를 준다 → null */
export function useConsultNote(bookingId?: string, enabled = true) {
  return useQuery({
    queryKey: ["consult-note", bookingId],
    enabled: !!bookingId && enabled,
    queryFn: () => api<ConsultNote>(`/api/v1/consultations/${bookingId}/note`).catch((e) => { if (e instanceof ApiError && e.status === 404) return null; throw e; }),
    refetchInterval: (q) => (q.state.data && ["pending", "processing"].includes(q.state.data.status) ? 5_000 : false),
  });
}

/** 같은 상담에 다시 올리면 서버가 앞 기록에 이어 붙인다. 이미 올라간 녹음이면(uploaded) 올린 것으로 보고 지금 기록을 준다 */
export function useUploadRecording(bookingId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return api<ConsultNote>(`/api/v1/consultations/${bookingId}/recordings`, { method: "POST", body: fd }).catch((e) => {
        if (e instanceof ApiError && (e.details as { uploaded?: boolean } | undefined)?.uploaded) return api<ConsultNote>(`/api/v1/consultations/${bookingId}/note`);
        throw e;
      });
    },
    onSuccess: (n) => qc.setQueryData(["consult-note", bookingId], n),
  });
}

export function useEditNote(bookingId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { content: NoteContent; confirm: boolean }) => api<ConsultNote>(`/api/v1/consultations/${bookingId}/note`, { method: "PATCH", body: JSON.stringify(v) }),
    onSuccess: (n) => qc.setQueryData(["consult-note", bookingId], n),
  });
}

/** [제안] 상담 취소·다시 잡기 (12/22 성주: 선생님·보호자 둘 다 취소 가능, 이유 필수).
 *  서버에 아직 없다 → 태웅님께 POST /consultations/{booking_id}/cancel {reason, reschedule} 요청함. 생기면 길·본문만 맞춘다.
 *  reschedule=true면 예약을 풀고 시간 고르기로 되돌린다(늦어져 밀린 상담 다시 잡기). */
export function useConsultCancel(requestId?: string) {
  const qc = useQueryClient();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: ["request", requestId] }), qc.invalidateQueries({ queryKey: ["consult-requests"] })]);
  return useMutation({
    mutationFn: (v: { bookingId: string; reason: string; reschedule: boolean }) =>
      api<{ id: string; status: string }>(`/api/v1/consultations/${v.bookingId}/cancel`, { method: "POST", body: JSON.stringify({ reason: v.reason, reschedule: v.reschedule }) }),
    onSuccess: refresh,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) return refresh(); },
  });
}

export type FaceEnrollment = { child_id: string; display_name: string; status: "none" | "processing" | "ready" | "failed"; updated_at: string | null };
export function useFaceEnrollments(classId: string) {
  return useQuery({
    queryKey: ["face-enrollments", classId],
    queryFn: () => api<{ items: FaceEnrollment[] }>(`/api/v1/classrooms/${classId}/face-enrollments`).then((r) => r.items),
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
}

/** 12/23 성주: 화상 중 마이크·카메라는 Jitsi 도구 막대로 끄고 켠다. 막대에는 마이크·카메라만 남기고(나가기·녹음은 우리 아래 막대),
    늘 보이게 하고, 휴대폰에서 앱 설치 화면으로 넘어가지 않게 한다. Jitsi 주소 뒤 #config.* 값(서버 변경 없음).
    12/24 들어가기 전 화면(prejoin) 끄기는 서버 설정(infra/jitsi/custom-config.js)에 둔다. 주소로 끄면 Jitsi가 마이크·카메라를 끈 채 들어가서
    양쪽 첫마디가 안 들렸다 */
export function jitsiRoomUrl(url: string) {
  if (!/^https?:/.test(url) || url.includes("#")) return url;
  const cfg: Record<string, unknown> = {
    "config.toolbarButtons": ["microphone", "camera"],
    "config.toolbarConfig.alwaysVisible": true,
    "config.disableDeepLinking": true,
  };
  return `${url}#${Object.entries(cfg).map(([k, v]) => `${k}=${encodeURIComponent(JSON.stringify(v))}`).join("&")}`;
}

/** 카메라·마이크를 한 번 열어 보고 바로 닫는다. 들어갈 수 있으면 true.
    화상 방(Jitsi)을 띄우기 전에 불러야 허용 창이 먼저 뜬다. 안 그러면 Jitsi가 먼저 카메라를 열려다 영어 오류 창을 띄운다(12/24 QA).
    카메라가 없는 교실 PC는 마이크만으로 들어간다. 사람이 거부했으면(NotAllowedError) 다시 묻지 않고 false */
export async function askMedia(): Promise<boolean> {
  const open = async (c: MediaStreamConstraints) => (await navigator.mediaDevices.getUserMedia(c)).getTracks().forEach((k) => k.stop());
  try {
    await open({ video: true, audio: true });
    return true;
  } catch (e) {
    if (e instanceof DOMException && e.name === "NotAllowedError") return false;
  }
  try {
    await open({ audio: true });
    return true;
  } catch {
    return false;
  }
}

export function recordingFailure(note: Pick<ConsultNote, "failure_message" | "failure_reason" | "status">) {
  if (note.failure_message) return note.failure_message;
  if (note.status === "failed") return "녹음을 기록으로 정리하지 못했어요. 녹음을 다시 올려 주세요.";
  return note.failure_reason ? "이어 녹음한 부분을 확인해 주세요." : null;
}
