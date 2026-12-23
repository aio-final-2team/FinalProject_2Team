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
