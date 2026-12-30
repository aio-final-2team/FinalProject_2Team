import { useEffect, useMemo, useRef } from "react";
import { useNotifications, useReadNotification } from "@/api/notifications";
import type { RequestDetail, RequestSummary } from "@/api/requests";
import { statusKind } from "./Todo";

/** 상세를 아직 못 읽었을 때(fallback) 진행 중인 상담을 시작 직후 바로 숨기지 않는 여유 시간 */
export const CONSULT_FALLBACK_MS = 60 * 60_000;

/** 답변이 온 문의: 읽기만 하면 된다 */
export const isAnsweredInquiry = (r: Pick<RequestSummary, "type" | "status">) =>
  r.type === "inquiry" && r.status === "sent_or_booked";

/** 답이 왔는데 아직 읽지 않은 문의(또는 웹 두 칸에서 열어 둔 문의) */
export const isFreshAnswer = (r: RequestSummary, unread: ReadonlySet<string>, held?: string | null) =>
  statusKind(r) === "wait" && isAnsweredInquiry(r) && (unread.has(r.id) || r.id === held);

/** 목록 요약(RequestSummary)과 상세 응답(RequestDetail)을 합친다.
 *  상세 API(RequestView)에 없는 urgent·next_action·care_date·consult_start가 목록 값을 undefined로 덮지 않게 지키고,
 *  상세의 최신 status·parent_confirmed_at으로 보호자 차례(next_action)를 일관되게 맞춘다. */
export function mergeRequestDetail(
  summary: RequestSummary,
  detail?: RequestDetail,
): RequestSummary & { body?: string; missing_fields?: string[]; parent_confirmed_at?: string | null } {
  if (!detail) return summary;
  const dr = detail.request;
  const merged: RequestSummary & { body?: string; missing_fields?: string[]; parent_confirmed_at?: string | null } = {
    ...summary,
    ...dr,
    urgent: dr.urgent ?? summary.urgent,
    care_date: dr.care_date ?? detail.care?.care_date ?? summary.care_date,
    consult_start: dr.consult_start ?? detail.consultation?.booking?.period.start ?? summary.consult_start,
  };
  if (dr.next_action === undefined) {
    if (dr.status === "needs_info") {
      merged.next_action =
        summary.next_action ??
        (dr.type === "consultation" && detail.consultation?.slots?.some((s) => s.status === "proposed")
          ? "시간을 골라 주세요"
          : "정보를 더 알려 주세요");
    } else if (dr.type === "complaint" && dr.status === "sent_or_booked" && !dr.parent_confirmed_at) {
      merged.next_action = summary.next_action ?? "답변을 확인해 주세요";
    } else {
      merged.next_action = null;
    }
  }
  return merged;
}

/** 보호자가 직접 답하거나 확인할 차례인지(상세 응답에 next_action이 빠져도 status·parent_confirmed_at으로 일관되게 판별) */
export function needsParentAction(r: RequestSummary & { parent_confirmed_at?: string | null }): boolean {
  const k = statusKind(r);
  if (k === "done" || k === "off") return false;
  if (r.status === "needs_info") return true;
  if (r.type === "complaint" && r.status === "sent_or_booked" && r.parent_confirmed_at !== undefined) {
    return !r.parent_confirmed_at;
  }
  return k === "me";
}

/** 급한 글인데 아직 선생님 답을 받지 못한 상태인지. 묻고 전하기 정렬·카드 전화 안내·요청 탭이 같은 뜻을 쓴다. */
export function isUrgentWaiting(r: RequestSummary & { parent_confirmed_at?: string | null }): boolean {
  if (!r.urgent) return false;
  const k = statusKind(r);
  if (k === "done" || k === "off") return false;
  if (needsParentAction(r)) return false;
  if (r.status === "sent_or_booked") return false;
  return true;
}

/** 묻고 전하기 첫 화면의 현재 요청 우선순위:
 *  1) 급한데 아직 답을 못 받은 글(전화 안내가 맨 앞)
 *  2) 선생님이 되물었거나 답장 확인·시간 고르기 차례
 *  3) 답이 새로 온 문의(아직 안 읽음)
 *  4) 같은 층이면 급한 글, 그다음 최신순 */
export function compareCurrentRequests(a: RequestSummary, b: RequestSummary, unread: ReadonlySet<string>): number {
  const urgentWait = (r: RequestSummary) => (isUrgentWaiting(r) ? 0 : 1);
  const myTurn = (r: RequestSummary) => (needsParentAction(r) ? 0 : 1);
  const fresh = (r: RequestSummary) => (isFreshAnswer(r, unread) ? 0 : 1);
  const urgentFlag = (r: RequestSummary) => (r.urgent ? 0 : 1);
  return (
    urgentWait(a) - urgentWait(b) ||
    myTurn(a) - myTurn(b) ||
    fresh(a) - fresh(b) ||
    urgentFlag(a) - urgentFlag(b) ||
    b.updated_at.localeCompare(a.updated_at)
  );
}

/** 끝났거나 지난 요청인지 판별한다. 요청 탭과 묻고 전하기가 같은 기준을 쓴다. */
export function isPastRequest(
  r: RequestSummary,
  opts: {
    unread: ReadonlySet<string>;
    held?: string | null;
    consultOver?: (id: string) => boolean;
    today?: string;
    now?: number;
  },
): boolean {
  const k = statusKind(r);
  if (k === "done" || k === "off") return true;
  if (r.type === "consultation" && r.status === "sent_or_booked" && !r.next_action) {
    if (opts.consultOver) {
      if (opts.consultOver(r.id)) return true;
    } else if (r.consult_start && Date.parse(r.consult_start) + CONSULT_FALLBACK_MS < (opts.now ?? Date.now())) {
      return true;
    }
  }
  if (k === "wait" && isAnsweredInquiry(r) && !isFreshAnswer(r, opts.unread, opts.held)) return true;
  if ((r.type === "medication" || r.type === "pickup") && opts.today && r.care_date && r.care_date < opts.today) return true;
  return false;
}

/** 읽지 않은 알림이 연결된 요청 번호 모음 */
export function useUnreadRequestIds() {
  const notis = useNotifications();
  const items = notis?.data?.items;
  const unread = useMemo(
    () => new Set((items ?? []).filter((n) => n.request_id && !n.read_at).map((n) => n.request_id!)),
    [items],
  );
  return { unread, isPending: !!notis?.isPending };
}

/** 답이 온 문의를 열면 그 요청의 알림을 읽음으로 바꾼다(12/24 #740). 알림을 거치지 않고 요청 탭·묻고 전하기에서 바로 열어도 '답이 왔어요'에서 내려간다 */
export function useReadAnswer(r?: Pick<RequestSummary, "id" | "type" | "status">) {
  const items = useNotifications()?.data?.items;
  const { mutate } = useReadNotification();
  const sent = useRef(new Set<number>());
  const id = r && isAnsweredInquiry(r) ? r.id : null;
  useEffect(() => {
    if (!id) return;
    items?.filter((n) => n.request_id === id && !n.read_at && !sent.current.has(n.id)).forEach((n) => {
      sent.current.add(n.id);
      mutate?.(n.id);
    });
  }, [id, items, mutate]);
}
