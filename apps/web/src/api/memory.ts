import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";

/**
 * 내 AI 기억 (API 31·삭제, 문서 3.25)과 개인 규칙 제안 결정 (API 20, 문서 3.17).
 * 서버 #377부터 세 역할이 쓴다. 새 칸(title·child_name·confirm_status·source)은 서버가 주기 전까지 없을 수 있다.
 * source가 memory(또는 없음)이면 id는 숫자, saved_answer·rule이면 uuid 문자열이다.
 */
export type MemoryKind = "rejection_reason" | "preference" | "tone" | "care_note" | "saved_answer" | "rule";
export type Memory = {
  id: number | string; kind: MemoryKind; reason_code: string | null; content: string; structured: Record<string, unknown>; created_at: string;
  title?: string; title_generated?: boolean; child_id?: string | null; child_name?: string | null;
  confirm_status?: "pending" | "confirmed" | "discarded" | null; confirmed_at?: string | null;
  source?: "memory" | "saved_answer" | "rule";
};

export const KIND_LABEL: Record<MemoryKind, string> = { rejection_reason: "거절한 이유", preference: "선호", tone: "말투", care_note: "돌봄 메모", saved_answer: "승인한 답", rule: "규칙" };
/** source=memory만 삭제한다. 구버전 서버는 source가 없으므로 숫자 id를 기억으로 본다. */
export const isDeletable = (m: Memory) => m.source === "memory" || (!m.source && typeof m.id === "number");
/** 새 기억으로 대체된 옛 기억 여부 */
export const isSuperseded = (m: Memory) => m.structured?.superseded_by != null;
/** 돌봄 메모 분류(알레르기·투약·귀가·건강) */
export const careCategory = (m: Memory) => (typeof m.structured?.category === "string" ? (m.structured.category as string) : null);
/** 알레르기 품목 목록 */
export const allergyItemsOf = (m: Memory): string[] =>
  Array.isArray(m.structured?.items) ? m.structured.items.filter((v): v is string => typeof v === "string" && !!v.trim()) : [];
/** 서버와 같은 표준 알레르기 문장. 본문이 이 모양과 다르면 옛 메모로 따로 보관한다 */
export function formatAllergyContent(items: string[]): string | null {
  if (!items.length) return null;
  const joined = items.join(", ");
  const full = `${joined} 알레르기가 있어요.`;
  if (full.length <= 80) return full;
  const short = `${joined} 알레르기`;
  return short.length <= 80 ? short : null;
}
/** 확인된 알레르기 행을 관리 품목 행과 그대로 둘 옛 메모로 나눈다 */
export function splitAllergyRows(rows: Memory[]) {
  const managed: Memory[] = [];
  const legacy: Memory[] = [];
  const items: string[] = [];
  for (const r of rows) {
    const parsed = allergyItemsOf(r);
    if (parsed.length > 0 && formatAllergyContent(parsed) === r.content) {
      managed.push(r);
      for (const food of parsed) if (!items.includes(food)) items.push(food);
    } else {
      legacy.push(r);
    }
  }
  const baseIds = rows.map((r) => r.id).filter((id): id is number => typeof id === "number");
  return { managed, legacy, items, baseIds };
}
/** 빠지는 품목이 있는 확인 카드의 단추 문구 */
export function allergyConfirmLabel(clear: boolean, removed: string[]): string {
  if (clear) return "모두 지우기";
  if (removed.length === 1) return `${removed[0]} 빼고 기억하기`;
  if (removed.length === 2) return `${removed[0]}, ${removed[1]} 빼고 기억하기`;
  if (removed.length > 2) return `${removed[0]} 외 ${removed.length - 1}개 빼고 기억하기`;
  return "기억하기";
}
/** 승인한 답·규칙의 상태(structured.status) */
export const statusOf = (m: Memory) => (typeof m.structured?.status === "string" ? (m.structured.status as string) : undefined);
/** 반려 이유 코드 → 담임이 읽는 말 (문서 4.1) */
export const REASON_LABEL: Record<string, string> = { wrong_fact: "사실이 달라요", tone: "말투가 맞지 않아요", missing_info: "정보가 부족해요", privacy: "개인정보 요청", policy: "원 운영 범위 밖", slot_unavailable: "상담 가능한 시간이 아니에요", room_unavailable: "상담실을 쓸 수 없어요", other: "그 밖의 이유" };

/** 서버는 한 번에 100개까지 준다. total까지 이어 받아 빠지는 기억이 없게 한다 */
async function allMemories(): Promise<Memory[]> {
  const items: Memory[] = [];
  for (let page = 1; ; page++) {
    const r = await api<{ items: Memory[]; total: number }>(`/api/v1/memories?size=100${page > 1 ? `&page=${page}` : ""}`);
    items.push(...r.items);
    if (!r.items.length || !(items.length < r.total)) return items;
  }
}
export const useMemories = () => useQuery({ queryKey: ["memories"], queryFn: allMemories });

/** 404는 이미 지워진 기억이다(두 번 눌렀거나 다른 화면에서 지움). 지우려던 대로 됐으니 실패로 알리지 않는다 */
export const forget = (id: number) => api<void>(`/api/v1/memories/${id}`, { method: "DELETE" }).catch((e) => { if (!(e instanceof ApiError && e.status === 404)) throw e; });
export function useDeleteMemory() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: forget, onSuccess: () => qc.invalidateQueries({ queryKey: ["memories"] }) });
}

/** 돌봄 메모 확인 (API 67): 그 아이 보호자만, 대기 중인 것만. 기억하기 remember · 기억하지 않기 discard */
export function useConfirmMemory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; decision: "remember" | "discard" }) => api<{ id: number; confirm_status: string }>(`/api/v1/memories/${v.id}/confirm`, { method: "POST", body: JSON.stringify({ decision: v.decision }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["memories"] });
      qc.invalidateQueries({ queryKey: ["request"] });
      qc.invalidateQueries({ queryKey: ["meals"] });
    },
  });
}

/** 보호자 직접 알레르기 저장(PUT /children/{id}/allergies). 빈 배열은 clear_all=true와 함께 보낸다 */
export function useSaveAllergies() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { childId: string; items: string[]; clear_all?: boolean; base_ids?: number[]; remove_note_ids?: number[] }) =>
      api<{ child_id: string; items: string[]; memory_id: number | null; content: string | null }>(`/api/v1/children/${v.childId}/allergies`, {
        method: "PUT",
        body: JSON.stringify({
          items: v.items,
          ...(v.clear_all ? { clear_all: true } : {}),
          ...(v.base_ids !== undefined ? { base_ids: v.base_ids } : {}),
          ...(v.remove_note_ids?.length ? { remove_note_ids: v.remove_note_ids } : {}),
        }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["memories"] });
      qc.invalidateQueries({ queryKey: ["request"] });
      qc.invalidateQueries({ queryKey: ["meals"] });
    },
  });
}

/** 승인한 답 끄기·켜기 (API 69). 끄면 AI가 다시 쓰지 않는다 */
export function useSavedAnswerStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; status: "off" | "active" }) => api<{ id: string; status: string }>(`/api/v1/saved-answers/${v.id}`, { method: "PATCH", body: JSON.stringify({ status: v.status }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["memories"] }),
  });
}

/** 규칙 제안 카드의 켜기·거절, 기억 화면의 활성 규칙 끄기 (API 20) */
export function useRuleDecision() {
  const qc = useQueryClient();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: ["cards"] }), qc.invalidateQueries({ queryKey: ["memories"] })]);
  return useMutation({
    mutationFn: (v: { ruleId: string; decision: "activate" | "decline" | "off" }) => api<{ rule: { id: string; status: string } }>(`/api/v1/memory-rules/${v.ruleId}/decision`, { method: "POST", body: JSON.stringify({ decision: v.decision }) }),
    onSuccess: refresh,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) return refresh(); },
  });
}
