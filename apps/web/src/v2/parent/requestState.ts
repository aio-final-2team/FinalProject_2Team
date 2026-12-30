import { useEffect, useMemo, useRef } from "react";
import { useNotifications, useReadNotification } from "@/api/notifications";
import type { RequestSummary } from "@/api/requests";
import { statusKind } from "./Todo";

/** 답변이 온 문의: 읽기만 하면 된다 */
export const isAnsweredInquiry = (r: Pick<RequestSummary, "type" | "status">) =>
  r.type === "inquiry" && r.status === "sent_or_booked";

/** 답이 왔는데 아직 읽지 않은 문의(또는 웹 두 칸에서 열어 둔 문의) */
export const isFreshAnswer = (r: RequestSummary, unread: ReadonlySet<string>, held?: string | null) =>
  statusKind(r) === "wait" && isAnsweredInquiry(r) && (unread.has(r.id) || r.id === held);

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
    } else if (r.consult_start && Date.parse(r.consult_start) < (opts.now ?? Date.now())) {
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
