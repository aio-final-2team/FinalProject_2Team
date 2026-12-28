import type { StaffReview } from "@/api/reviews";
import { WARNING } from "@/domain/cardWarnings";

/** 답장 초안을 지금 보내도 되는지. 받은함 글과 AI에게 묻기가 같은 답을 내야 해서 한곳에 둔다 */
export type DraftCard = {
  card: {
    draft: { text?: string; risk_reason?: string; teacher_note?: string; no_evidence?: boolean; partial?: boolean; conflict?: boolean };
    check_result: { passed?: boolean; issues?: { field: string; problem: string }[] } | null;
  };
  warnings?: string[];
  timeline: { action: string; detail?: { code?: string; hold_id?: string } | null }[];
};

/** 초안이 비었거나 확인이 필요한 까닭. 서버가 준 것을 모두 돌려주고, 없으면 지어내지 않는다 */
export function draftReasons(d: DraftCard): string[] {
  const { draft, check_result: check } = d.card;
  const flags = (d.warnings ?? []).filter((w) => w !== "no_evidence" && (draft.text?.trim() || w !== "check_unavailable"));
  return [...new Set([
    draft.risk_reason, draft.conflict ? "자료끼리 내용이 달라요. 어느 쪽이 맞는지 확인해 주세요." : undefined,
    ...(check?.issues ?? []).map((i) => i.problem), ...flags.map((w) => WARNING[w] && `${WARNING[w]}.`),
  ].filter((x): x is string => !!x?.trim()))];
}

/** 고쳐 쓴 글만 보낼 수 있는 초안(서버 규칙): 검사를 통과하지 못했거나, 근거가 모자라 멈춘 것(H3)이 아직 풀리지 않았다 */
export function editOnly(d: DraftCard): "unchecked" | "gap" | undefined {
  const { draft, check_result: check } = d.card;
  if (!draft.text?.trim()) return undefined;
  if (check?.passed === false) return "unchecked";
  const freed = new Set(d.timeline.filter((t) => t.action === "resumed").map((t) => t.detail?.hold_id));
  const held = d.timeline.some((t) => t.action === "held" && t.detail?.code === "H3" && !freed.has(t.detail.hold_id));
  return held && (draft.conflict || (draft.no_evidence && !draft.partial)) ? "gap" : undefined;
}

/** 받은함에 카드가 있는 답장 확인. 받은함 숫자가 이미 세므로 홈 메뉴 숫자에서는 뺀다 */
export const replyCard = (r: StaffReview) => !!r.target.card_id && ["reply_draft", "needs_info"].includes(r.kind) && ["inquiry", "complaint", "consultation"].includes(r.target.work_type);

/**
 * AI가 멈추고 확인을 부탁한 답장 가운데 받은함의 그 글에서 끝낼 수 있는 것(12/28).
 * 근거가 모자란 글(H3)은 고쳐 보내면, 긴급인지 못 정한 문의·민원(H6)은 글에서 정하면 서버가 확인도 함께 닫는다(cards.py _lock_items).
 * 도구 장애(H2) 같은 다른 보류는 보내기가 막혀(409) '다시 점검'으로만 풀린다. 같은 글에서 답장 칸 대신 다시 점검 단추를 보인다.
 */
export function inboxReply(r: StaffReview) {
  const w = r.target.work_type;
  return replyCard(r) && (r.reason.match(/\bH\d\b/g) ?? []).every((c) => c === "H3" || (c === "H6" && w !== "consultation"));
}

/**
 * 화면에 보일 단추. 확인만 하면 끝나는 일에는 다시 점검을 두지 않는다(12/28 성주).
 * 확인으로 풀리지 않는 보류(H6 말고 모두)가 있으면 다시 점검이 유일한 길이라 남긴다(서버 review_actions.py can_release_risk).
 */
export const reviewActions = (r: Pick<StaffReview, "allowed_actions" | "reason">) =>
  r.allowed_actions.includes("confirm") && (r.reason.match(/\bH\d\b/g) ?? []).every((c) => c === "H6") ? r.allowed_actions.filter((x) => x !== "recheck") : r.allowed_actions;

/** 섞인 부탁의 이름. 서버가 이어 갈 수 있게 해 주는 것은 문의와 상담뿐이다(followup_allowed) */
export const MIXED: Record<string, string> = { inquiry: "문의", consultation: "상담" };
export const mixedNames = (list?: StaffReview[]) => [...new Set((list ?? []).map((r) => MIXED[r.target.work_type]).filter(Boolean))];
/** 글 제목에 쓸 이름. 상담 글에 상담 부탁이 하나 더 있어도 같은 말을 두 번 적지 않는다 */
export const allNames = (own: string, list?: StaffReview[]) => [...new Set([own, ...mixedNames(list)])];

/** 글 하나에 두 가지 일이 온 것을 알리는 말. 글 종류를 모르면 지어내지 않고 부탁만 적는다 */
export const togetherLine = (type: string | null | undefined, work: string) => {
  if (type === "consultation" && work === type) return "상담 부탁이 하나 더 있어요"; /* 상담 하나에 시간 하나라 둘째는 따로 이어 간다 */
  const first = ({ inquiry: "문의와", complaint: "민원과", consultation: "상담과" } as Record<string, string>)[type ?? ""];
  return first ? `${first} ${work === "consultation" ? "상담이" : "문의가"} 함께 왔어요` : work === "consultation" ? "상담 부탁이 있어요" : "문의가 있어요";
};

/** 한 건이면 그 일, 여러 건이면 "하늘 외 2건". 이름은 서버가 준 것만 쓰고, 없으면 건수로 적는다 */
export const lineOf = (one: string, name: string | null | undefined, n: number, many: string) => (n === 1 ? one : name ? `${name} 외 ${n - 1}건` : `${many} ${n}건`);
