import type { Card } from "./types";

/**
 * 원장이 글을 열었을 때 알려 줄 한 줄: 지금 누구 차례이고 보호자께 답이 갔는지.
 * next는 같은 글을 이어 맡은 열린 카드다. 보고를 끝낸 카드를 열면 그 카드의 담당이 답할 차례다.
 */
export function turnLine(c: Card, next?: Card): string {
  const consult = c.type === "consultation";
  if (c.status === "completed" || c.status === "rejected") return "끝난 글이에요.";
  if (c.status === "sent_or_booked") return consult ? "상담 시간이 정해졌어요." : "보호자께 답이 갔어요.";
  if (c.status === "needs_info") return "보호자가 답할 차례예요.";
  if (c.kind === "director_report" && !c.closed && c.status !== "escalated") return "원장님이 확인할 글이에요.";
  const owner = (next ?? c).assignee;
  const who = !owner ? "담당 선생님을 정할 차례예요."
    : owner.role === "director" ? "원장님이 답할 차례예요."
    : `${owner.name.replace(/ ?선생님$/, "")} 선생님이 ${(next ?? c).kind === "consult_slots" ? "상담 시간을 정할" : "답할"} 차례예요.`;
  const turn = c.status === "escalated" ? "원장님이 지시할 차례예요." : c.status === "on_hold" ? "미뤄 둔 글이에요." : who;
  /* 이미 답을 보낸 카드를 다시 연 것이면 '아직'이라고 하지 않는다 */
  return c.closed && c.kind !== "director_report" ? turn : `${turn} 보호자께는 아직 답이 안 갔어요.`;
}
