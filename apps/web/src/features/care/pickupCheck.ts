/** 등록 안 된 분 하원의 직접 확인 선택지와 표시 문구. 담임·원장 화면이 함께 쓴다. */
export type PickupCheckMethod = "guardian_call" | "guardian_direct" | "id_checked" | "both";
export type PickupCheckStep = "confirm" | "complete";
export type PickupCheckRecord = { step: PickupCheckStep; method: PickupCheckMethod | null; at: string; by?: string | null };
export type PickupCheckOption = { value: PickupCheckMethod; label: string; short: string };

export const PICKUP_CHECK_OPTIONS: Record<PickupCheckStep, readonly PickupCheckOption[]> = {
  confirm: [
    { value: "guardian_call", label: "보호자에게 전화로 확인했어요", short: "보호자 전화 확인" },
    { value: "guardian_direct", label: "보호자와 직접 확인했어요", short: "보호자 직접 확인" },
    { value: "id_checked", label: "오신 분의 신분을 확인했어요", short: "오신 분 신분 확인" },
  ],
  complete: [
    { value: "id_checked", label: "오신 분의 신분을 확인했어요", short: "오신 분 신분 확인" },
    { value: "guardian_call", label: "보호자에게 전화로 확인했어요", short: "보호자 전화 확인" },
    { value: "both", label: "보호자 확인과 신분 확인을 모두 했어요", short: "보호자·신분 모두 확인" },
  ],
};

const METHOD_SHORT: Record<PickupCheckMethod, string> = {
  guardian_call: "보호자 전화 확인",
  guardian_direct: "보호자 직접 확인",
  id_checked: "오신 분 신분 확인",
  both: "보호자·신분 모두 확인",
};

export const pickupCheckPrompt = (step: PickupCheckStep) =>
  step === "confirm" ? "무엇을 직접 확인했나요?" : "보내기 전에 무엇을 직접 확인했나요?";

export const pickupCheckLabel = (method: PickupCheckMethod | null | undefined) =>
  method ? METHOD_SHORT[method] ?? "직접 확인" : "확인 방법 미기록";

export function formatCheckAt(iso: string, today: string): string {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "";
  const kst = new Date(ms + 9 * 3600_000).toISOString();
  const day = kst.slice(0, 10), hm = kst.slice(11, 16);
  return day === today ? hm : `${Number(day.slice(5, 7))}월 ${Number(day.slice(8, 10))}일 ${hm}`;
}

export const pickupCheckLine = (record: PickupCheckRecord, today: string) =>
  [record.step === "confirm" ? "확인" : "인계", record.by?.trim() || null, pickupCheckLabel(record.method), formatCheckAt(record.at, today) || null]
    .filter(Boolean).join(" · ");

export function pickupCheckSummary(
  c: { type: string; unregistered_pickup?: boolean; pickup_recheck?: boolean; next_action?: string | null; pickup_checks?: PickupCheckRecord[] },
  shortLabel: string,
): string | null {
  if (c.type !== "pickup" || !(c.unregistered_pickup || c.pickup_recheck)) return null;
  if (c.next_action === "complete" && c.pickup_checks?.length) {
    return `${shortLabel} · ${pickupCheckLabel(c.pickup_checks[c.pickup_checks.length - 1].method)}`;
  }
  return `${shortLabel} · 직접 확인 필요`;
}
