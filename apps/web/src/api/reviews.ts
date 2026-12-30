import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "@/app/session";
import { cardHeading, type CardItem } from "./cards";
import { api, ApiError } from "./client";
import type { MissingField } from "@/domain/notes";
import type { RequestType } from "./requests";

export type ReviewAction = "confirm" | "recheck" | "create_followup";
export type ReviewEventConflict = { kind?: string; date?: string; written?: string; weekday?: string; dates?: string[] };
export type StaffReview = {
  id: string;
  version: number;
  kind: "needs_info" | "daily_note" | "consult_slots" | "director_report" | "consult_summary" | "reply_draft";
  reason: string;
  hold_codes?: string[];
  risk_level?: string;
  /** 받은함의 그 글에서 끝낼 수 있는지, 확인을 누르면 끝나는지. 서버가 정하고, 없으면 아니라고 본다 */
  can_resolve_in_inbox?: boolean;
  confirm_resolves?: boolean;
  reason_note?: string | null;
  missing_fields?: MissingField[];
  /** 상담 준비로 모은 자료. 예약 담임에게만 온다 */
  preparation?: { summaries: string[]; observations: string[] };
  child_name?: string | null;
  request_preview?: string | null;
  request_text?: string | null;
  event_check?: { document_id: string | null; document_title: string; conflicts: ReviewEventConflict[] } | null;
  target: {
    work_type: RequestType | "photo" | "daily_note" | "consult_prep" | "consult_summary" | "event_check" | "correction";
    source_kind: string;
    source_id: string;
    card_id: string | null;
    daily_note_id: string | null;
    consultation_note_id: string | null;
  };
  allowed_actions: ReviewAction[];
};
export type PreparationNote = { date: string; text: string };
/** changes: 빈 목록은 이어지는 변화가 없는 것, null은 AI가 답하지 못한 것 */
type Preparation = { summaries: string[]; observations: string[]; notes: PreparationNote[]; changes: { text: string; dates: string[] }[] | null };
type Page<T> = { items: T[]; total: number; page: number; size: number };
type Decision = { id: string; version: number; action: ReviewAction };
type ReviewResult = Decision & { followup_request_id: string | null };
const path = "/api/v1/staff/reviews";

const MAX_PAGES = 100;

// 구형 WebView에서도 화면을 떠나거나 한 쪽이 20초를 넘기면 요청을 끊는다.
async function readPage<T>(url: string, signal: AbortSignal) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (signal.aborted) throw new DOMException("요청 취소", "AbortError");
  signal.addEventListener("abort", abort);
  const timer = window.setTimeout(abort, 20_000);
  try {
    return await api<Page<T>>(url, { signal: controller.signal });
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", abort);
  }
}

// 앞쪽에서 한 건이 빠지면 다음 쪽 첫 건을 놓친다. 총수가 바뀌면 한 번만 처음부터 읽는다.
async function readAll<T extends { id: string }>(url: string, signal: AbortSignal, restart = true): Promise<T[]> {
  const rows = new Map<string, T>();
  let total: number | undefined;
  let size: number | undefined;
  for (let page = 1; page <= MAX_PAGES; page++) {
    const data = await readPage<T>(`${url}page=${page}&size=100`, signal);
    if (total !== undefined && total !== data.total) {
      if (restart) return readAll<T>(url, signal, false);
      break;
    }
    total = data.total;
    size ??= data.size;
    if (data.page !== page || data.size !== size || !Number.isSafeInteger(size) || size <= 0 || size > 100
      || !Number.isSafeInteger(total) || total < 0 || total > size * MAX_PAGES
      || data.items.length !== Math.min(size, total - rows.size)) break;
    for (const item of data.items) {
      if (!item.id) throw new ApiError(409, "목록의 항목을 확인하지 못했어요.");
      rows.set(item.id, item);
    }
    if (rows.size !== Math.min(page * size, total)) break;
    if (rows.size === total) return [...rows.values()];
  }
  throw new ApiError(409, "목록이 바뀌었어요. 다시 불러와 주세요.");
}

function useReviewKey() {
  const { user } = useSession();
  return ["staff", "reviews", user?.org_id, user?.id];
}

export function useReviewList(cardId?: string | false) {
  const key = useReviewKey();
  return useQuery({
    queryKey: cardId ? ["cards", "detail", cardId, ...key] : key,
    enabled: cardId !== false,
    queryFn: ({ signal }) => readAll<StaffReview>(`${path}?`, signal),
    retry: false,
    gcTime: 0,
    staleTime: 0,
    refetchInterval: cardId ? false : 30_000,
    refetchOnWindowFocus: !!cardId,
  });
}

/** 담임이 여는 상담 준비. sourceId는 예약 번호나 담임 지시 번호다. 알림장이 그대로면 서버가 전에 찾은 것을 준다.
    find가 거짓이면 AI를 기다리지 않고 지난 알림장부터 받는다 */
export function usePreparation(sourceId: string, find: boolean) {
  const { user } = useSession();
  return useQuery({
    queryKey: ["consult-prep", user?.org_id, user?.id, sourceId, find],
    queryFn: ({ signal }) => api<Preparation>(`/api/v1/staff/instructions/${sourceId}/preparation?find=${find}`, { signal }),
    retry: false,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
}

async function myConsultations(userId: string | undefined, signal: AbortSignal) {
  if (!userId) return [];
  const cards = await readAll<CardItem>("/api/v1/cards?assignee=me&kind=consult_slots&", signal);
  return cards.filter((c) => c.kind === "consult_slots" && c.assignee?.id === userId);
}

// 검토 목록을 다시 읽을 때 담당도 다시 대조한다. 검토 한 건마다 상세를 요청하지 않는다.
export function useReviewConsultations(enabled: boolean, updatedAt: number) {
  const { user } = useSession();
  return useQuery({
    queryKey: ["cards", "review-consultations", user?.org_id, user?.id, updatedAt],
    enabled: enabled && user?.role === "teacher",
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const cards = await myConsultations(user?.id, signal);
      return new Map(cards.map((card) => {
        const heading = cardHeading(card);
        return [card.id, { ...heading, choices: card.parent_choice_count }];
      }));
    },
  });
}

// 카드 상세에는 담당이 없다. 검토함의 노출 여부로 담당을 추측하지 않는다.
export function useMyConsultation(cardId?: string, version?: number) {
  const { user } = useSession();
  return useQuery({
    queryKey: ["cards", "detail", cardId, "assignee", user?.org_id, user?.id, version],
    enabled: !!cardId && user?.role === "teacher",
    gcTime: 0,
    staleTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const cards = await myConsultations(user?.id, signal);
      const mine = cards.find((c) => c.id === cardId);
      if (mine && version !== undefined && mine.version !== version) throw new ApiError(409, "카드가 바뀌었어요.");
      return mine?.parent_choice_count ?? null;
    },
  });
}

export function useStaffReviews() {
  const qc = useQueryClient();
  const queryKey = useReviewKey();
  const list = useReviewList();
  const decide = useMutation({
    mutationFn: ({ id, version, action }: Decision & { consultCard?: string }) =>
      api<ReviewResult>(`${path}/${id}/decisions`, {
        method: "POST",
        headers: { "Idempotency-Key": `review-${id}-${version}-${action}` },
        body: JSON.stringify({ version, action }),
      }),
    // 보류가 남은 건은 확인 후에도 목록에 남는다. 충돌이나 응답 유실 때도 재전송 없이 최신 판을 받는다.
    onSettled: async (_, __, { consultCard }) => {
      if (consultCard) await qc.invalidateQueries({ queryKey: ["cards", "detail", consultCard] });
      await qc.invalidateQueries({ queryKey });
    },
  });
  return { list, decide };
}

export type PlacedCard = CardItem & { filter: string };
/** 요청 번호로 받은함의 글을 찾는다. 지금 할 일부터 끝난 글까지 차례로 읽고, 모두 찾으면 멈춘다. 글이 없는 요청은 결과에 없다 */
export async function findCardsOf(ids: string[], signal: AbortSignal = new AbortController().signal) {
  const found = new Map<string, PlacedCard>();
  for (const filter of ["needs_review", "uncertain", "in_progress", "on_hold", "done"]) {
    if (found.size === ids.length) break;
    const cards = await readAll<CardItem>(`/api/v1/cards?filter=${filter}&`, signal);
    for (const id of ids) {
      if (found.has(id)) continue;
      const mine = cards.filter((c) => c.request_id === id);
      const card = mine.find((c) => c.kind !== "director_report") ?? mine[0];
      if (card) found.set(id, { ...card, filter });
    }
  }
  return found;
}
export function useCardsOf(requestIds: string[]) {
  const ids = [...new Set(requestIds)].sort();
  return useQuery({
    queryKey: ["v2-inbox", "cards-of", ...ids],
    enabled: ids.length > 0,
    refetchInterval: 30_000,
    queryFn: ({ signal }) => findCardsOf(ids, signal),
  });
}

/** 한 글에 다른 부탁(문의에 상담, 상담에 문의)이 섞인 확인. 받은함의 그 글에서 끝낸다(12/28 성주) */
export function useFollowups(on = true) {
  const list = useReviewList(on ? undefined : false);
  const mixed = (list.data ?? []).filter((r) => r.target.source_kind === "request" && r.allowed_actions.includes("create_followup"));
  const cards = useCardsOf(mixed.map((r) => r.target.source_id));
  const cardOf = (r: StaffReview) => cards.data?.get(r.target.source_id);
  const byCard = new Map<string, StaffReview[]>();
  for (const r of mixed) { const c = cardOf(r); if (c) byCard.set(c.id, [...(byCard.get(c.id) ?? []), r]); }
  /* 답장은 끝났거나 기다리는 중이라 '선생님 차례'에 없는 글. 이어 갈 일이 남아 있으니 선생님 차례에 함께 보인다 */
  const left = [...new Map(mixed.flatMap((r) => { const c = cardOf(r); return c && !["needs_review", "uncertain"].includes(c.filter) ? [[c.id, c] as const] : []; })).values()];
  return { mixed, cardOf, byCard, left, loading: list.isLoading || (mixed.length > 0 && cards.isLoading), failed: list.isError || cards.isError,
    refetch: () => { void list.refetch(); if (mixed.length) void cards.refetch(); } };
}
