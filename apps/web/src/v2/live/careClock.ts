import { careDay, type CareItem } from "@/api/care";

/** 'HH:MM'을 하루 중 몇 분째인지로. 시각이 아닌 글('점심 식후')이나 없으면 null */
export const clockMinutes = (time: string | null | undefined) => {
  const match = time?.trim().match(/^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$/);
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
};

/**
 * 줄 세우기용 시각(화면에는 보호자가 쓴 글 그대로 보인다). '오후 2시 30분'처럼 시각이 하나로 정해지는 글만 읽는다.
 * 오전·오후를 모르는 '2시', 시각이 둘 이상이거나 '10분 전'이 붙은 글은 null
 */
export const orderMinutes = (time: string | null | undefined) => {
  const exact = clockMinutes(time);
  if (exact !== null || !time) return exact;
  const found = [...time.matchAll(/(오전|오후)?\s*(\d{1,2})\s*시(?!간)(?:\s*(\d{1,2})\s*분|\s*(반))?/g)];
  if (found.length !== 1 || /\d\s*분\s*전|시\s*전|:/.test(time)) return null;
  const [, half, h, m, ban] = found[0];
  const hour = Number(h), minute = ban ? 30 : Number(m ?? 0);
  if (hour > 23 || minute > 59 || (half && (hour < 1 || hour > 12)) || (!half && hour < 12)) return null;
  return (half ? (hour % 12) + (half === "오후" ? 12 : 0) : hour) * 60 + minute;
};

/** 한국 시각으로 지금이 하루 중 몇 분째인지 */
export const kstMinutes = (now = Date.now()) => {
  const d = new Date(now + 9 * 3600_000);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
};

/**
 * 시각이 지났는데 아직 안 끝난 일인가. 숫자 시각이 있고 할 날(care_date)이 오늘인 건만 본다. 어제 부탁한 오늘 약도 센다(12/24).
 * 시각이 없는 투약('점심 식후')은 언제까지인지 알 수 없어서 지났다고 하지 않는다.
 */
export const isLate = (c: Pick<CareItem, "status" | "care_date" | "created_at" | "updated_at">, time: string | null, now = Date.now()) => {
  const minutes = clockMinutes(time);
  const open = c.status === "received" || c.status === "assigned";
  const today = new Date(now + 9 * 3600_000).toISOString().slice(0, 10);
  return open && minutes !== null && careDay(c) === today && minutes < kstMinutes(now);
};
