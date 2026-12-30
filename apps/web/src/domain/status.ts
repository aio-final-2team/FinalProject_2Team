/**
 * T04 공통 상태와 화면 표시 이름 (Docs/Step2/유치온_T04_흐름권한명세.md 2장).
 * 화면은 상태 이름을 직접 쓰지 않고 항상 이 표를 거친다. 그래야 화면마다 이름이 달라지지 않는다.
 */
export const STATUSES = [
  "received",
  "classified",
  "needs_info",
  "assigned",
  "awaiting_review",
  "escalated",
  "on_hold",
  "approved",
  "sent_or_booked",
  "completed",
  "rejected",
] as const;
export type Status = (typeof STATUSES)[number];

/** 상태 색은 브랜드 색만 쓴다: 할 일 = 블루, 답 왔음 = 라벤더, 완료 = 민트, 기다림 = 회색, 긴급 = 네이비 채움 */
export type Tone = "action" | "answered" | "done" | "wait" | "urgent";

type Label = { label: string; tone: Tone };

export const PARENT_LABEL: Record<Status, Label> = {
  received: { label: "접수됨", tone: "wait" },
  classified: { label: "접수됨", tone: "wait" },
  needs_info: { label: "정보가 더 필요해요", tone: "action" },
  assigned: { label: "선생님께 전달됨", tone: "wait" },
  awaiting_review: { label: "선생님 확인 중", tone: "wait" },
  escalated: { label: "원장님 확인 중", tone: "wait" },
  on_hold: { label: "확인이 늦어지고 있어요", tone: "wait" },
  approved: { label: "선생님 확인 완료", tone: "answered" },
  sent_or_booked: { label: "답변 도착", tone: "answered" },
  completed: { label: "완료", tone: "done" },
  rejected: { label: "처리할 수 없는 요청", tone: "wait" },
};

export const STAFF_LABEL: Record<Status, Label> = {
  received: { label: "접수", tone: "wait" },
  classified: { label: "미배정", tone: "wait" },
  needs_info: { label: "학부모 응답 대기", tone: "wait" },
  assigned: { label: "준비 중", tone: "wait" },
  awaiting_review: { label: "확인 필요", tone: "action" },
  escalated: { label: "원장 보고", tone: "action" },
  on_hold: { label: "보류", tone: "wait" },
  approved: { label: "승인됨", tone: "answered" },
  sent_or_booked: { label: "보냈어요", tone: "answered" },
  completed: { label: "완료", tone: "done" },
  rejected: { label: "거절", tone: "wait" },
};

export type RequestType = "inquiry" | "consultation" | "complaint" | "medication" | "pickup";
export const TYPE_LABEL: Record<RequestType, string> & Record<string, string> = { inquiry: "문의", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" };

/** 감독 AI가 정한 요청 의도(#408): 알려 주는 말인지, 해 달라는 말인지. 투약·귀가는 늘 부탁. 교직원 화면에만 쓴다 */
export type RequestIntent = "notice" | "ask";
export const INTENT_LABEL: Record<RequestIntent, string> = { notice: "알림", ask: "부탁" };

/** 민원 위험 등급 (T04 2.3). 학부모에게는 보이지 않는다. */
export type Risk = "normal" | "urgent" | "judge";

/** 교직원 받은함 필터 6개 (T04 2.2, 합의 5) */
export const INBOX_FILTERS = [
  { key: "review", label: "확인 필요" },
  { key: "judge", label: "판단 필요" },
  { key: "unassigned", label: "미배정" },
  { key: "hold", label: "보류" },
  { key: "progress", label: "진행 중" },
  { key: "done", label: "완료" },
] as const;
export type InboxFilter = (typeof INBOX_FILTERS)[number]["key"];

/** 다시 잡은 상담의 앞선 취소 이력은 현재 요청의 취소가 아니에요. */
export const isCancelled = (r?: { status: string; resolution?: string }) =>
  r?.status === "rejected" && r.resolution === "cancelled";

/** 보낸 알림장 답장이 더 챙길 일 없이 끝났는지. 보냈거나 마친 답장과 거절·취소된 답장이 끝남이다 */
export const NOTE_REPLY_DONE_STATUSES = ["sent_or_booked", "completed", "rejected"] as const;
export const isNoteReplyDone = (status?: string | null) =>
  (NOTE_REPLY_DONE_STATUSES as readonly string[]).includes(status ?? "");

/** 단계 아래에 적는 시각. '선생님 확인'에는 적지 않는다. 서버의 review는 선생님께 넘긴 때라, 아직 안 본 글도 그 시각에 본 것처럼 읽혔다(12/30 QA) */
export function progressTimes(created?: string, timeline: { stage?: string | null; at: string }[] = [], latestAnswer = false) {
  const first = (stage: string) => timeline.find((item) => item.stage === stage)?.at;
  return [created, undefined, latestAnswer ? timeline.filter((item) => item.stage === "answered").at(-1)?.at : first("answered"), timeline.filter((item) => item.stage === "closed").at(-1)?.at];
}

/** 보호자 상담 예약(sent_or_booked)은 끝난 상담이 아니다. */
export const isClosedRequest = (status?: string | null) => status === "completed" || status === "rejected";
export const isOpenCare = (status?: string | null) => status === "received" || status === "assigned";
export const isClosedCard = (status?: string | null) => status === "done" || status === "rejected";

/** 새 카드 판단은 명시값을 보존하고, 그 칸이 없던 응답만 원래 보낸 답장 잠금을 쓴다. */
export function isCardReplyDone(card: { status: string; is_closed?: boolean | null }) {
  if (Object.prototype.hasOwnProperty.call(card, "is_closed")) return card.is_closed === true;
  return isClosedCard(card.status) || card.status === "approved" || card.status === "sent"
    || card.status === "sent_or_booked" || card.status === "completed";
}
