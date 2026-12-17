import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "@/app/session";
import { api, uuid } from "./client";
import type { RequestType } from "./requests";

export type ReviewAction = "confirm" | "recheck" | "create_followup";
export type StaffReview = {
  id: string;
  version: number;
  kind: "needs_info" | "daily_note" | "consult_slots" | "director_report" | "consult_summary" | "reply_draft";
  reason: string;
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
type ReviewList = { items: StaffReview[]; total: number; page: number; size: number };
type Decision = { id: string; version: number; action: ReviewAction };
type ReviewResult = Decision & { followup_request_id: string | null };
const path = "/api/v1/staff/reviews";

// 앞쪽이 전부 읽기 전용이어도 다음 쪽의 내 검토를 찾는다. 조회 중 순서가 바뀌면 같은 건은 한 번만 보인다.
async function loadReviews(signal: AbortSignal) {
  const reviews = new Map<string, StaffReview>();
  for (let page = 1; ; page++) {
    const result = await api<ReviewList>(`${path}?page=${page}&size=100`, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    });
    for (const item of result.items) reviews.set(item.id, item);
    if (!result.items.length || page * result.size >= result.total) return [...reviews.values()];
  }
}

function useReviewKey() {
  const { user } = useSession();
  return ["staff", "reviews", user?.org_id, user?.id];
}

export function useReviewList() {
  return useQuery({
    queryKey: useReviewKey(),
    queryFn: ({ signal }) => loadReviews(signal),
    gcTime: 0,
    staleTime: 0,
    refetchOnWindowFocus: false,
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
        headers: { "Idempotency-Key": uuid() },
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
