import type { Memory, MemoryKind } from "../api/memory";

/** 선생님 'AI 기억'에서 기억을 어디에 쓰는지(12/29 성주). 서버가 실제로 꺼내 쓰는 것과 아닌 것을 나눈다.
    말투 load_tones(문의 답장·알림장 초안), 승인한 답 find_saved_answer(문의 답장), 규칙 active_rules(답장·상담 시간 후보).
    거절한 이유는 같은 이유가 세 번 쌓여 규칙으로 제안될 때만 읽고, 선호는 보호자 것만 읽는다 */
export const MEMORY_USE: { kind: MemoryKind; line: string }[] = [
  { kind: "rule", line: "답장을 쓰거나 상담 시간을 고를 때 반영해요. 지금은 끄면 다시 켤 수 없어요" },
  { kind: "tone", line: "문의 답장과 알림장 초안을 쓸 때 최근 것부터 참고해요" },
  { kind: "saved_answer", line: "비슷한 문의가 오면 표현을 참고해요. 사실은 원 자료에서 다시 찾아요" },
];
const status = (m: Memory) => (typeof m.structured?.status === "string" ? (m.structured.status as string) : "active");
/** 상담실 규칙은 켜도 서버에 읽는 곳이 없다(#839 태웅님 확인). 서버가 읽기 시작하면 이 줄을 뺀다 */
const unread = (m: Memory) => m.kind === "rule" && m.reason_code === "room_unavailable";
export const inUse = (m: Memory) => m.kind === "tone" || (!unread(m) && (m.kind === "rule" || m.kind === "saved_answer") && status(m) === "active");
/** 쓰지 않는 까닭 한마디. 없으면 적지 않는다 */
export function whyIdle(m: Memory): string {
  if (m.kind === "saved_answer") return status(m) === "invalidated" ? "근거 자료가 바뀌어 더 쓰지 않아요" : "꺼짐";
  if (m.kind !== "rule") return "";
  if (unread(m) && status(m) === "active") return "아직 상담 후보에 반영하지 못해요";
  return status(m) === "proposed" ? "받은함에서 켤지 정해 주세요" : status(m) === "declined" ? "켜지 않기로 했어요" : "꺼짐";
}
export function splitMemories(items: Memory[]) {
  /* 기억하지 않기로 한 것은 보이지 않는다. 꺼 둔 상담 시간은 설정하는 '바쁜 시간'에만 있고, 여기에는 켜서 확정된 것만 보인다 */
  const kept = items.filter((m) => m.confirm_status !== "discarded" && !(isHoursRule(m) && status(m) === "off"));
  const used = MEMORY_USE.map((u) => ({ ...u, items: kept.filter((m) => m.kind === u.kind && inUse(m)) })).filter((u) => u.items.length);
  return { used, idle: kept.filter((m) => !inUse(m)) };
}

/** 상담 시간 규칙은 '바쁜 시간'에서 본다. 서버는 켜 둔 규칙의 시간에서 바쁜 시간을 뺀 때만 상담 후보로 준다(slots.rule_bounds) */
export const isHoursRule = (m: Memory) => m.kind === "rule" && m.reason_code === "slot_unavailable";
/** 켠 규칙이 있으면 그것, 없으면 가장 최근에 끈 규칙. 제안 중이거나 켜지 않기로 한 것은 받은함의 일이라 뺀다 */
export function hoursRule(items: Memory[]): Memory | undefined {
  const mine = items.filter((m) => isHoursRule(m) && ["active", "off"].includes(status(m)));
  return mine.find(inUse) ?? mine.sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
}
const HM = /^([01]\d|2[0-3]):[0-5]\d$/;
const DAYS = "월화수목금토일";
/** 규칙의 after·before·weekdays를 사람이 읽는 시간으로. 시간이 없는 규칙이면 null */
export function hoursText(m: Memory): string | null {
  const at = (key: string) => { const v = m.structured?.[key]; return typeof v === "string" && HM.test(v) ? v : ""; };
  const [a, b] = [at("after"), at("before")];
  if (!a && !b) return null;
  const w = m.structured?.weekdays;
  const days = Array.isArray(w) ? w.filter((d): d is number => typeof d === "number" && d >= 0 && d <= 6).sort((x, y) => x - y).map((d) => DAYS[d]).join(", ") : "";
  return `${days ? `${days}요일 ` : ""}${a && b ? `${a} ~ ${b}` : a ? `${a}부터` : `${b}까지`}`;
}
