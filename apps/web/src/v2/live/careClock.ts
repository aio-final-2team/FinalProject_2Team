import type { CareItem } from "@/api/care";

/** 'HH:MM'을 하루 중 몇 분째인지로. 시각이 아닌 글('점심 식후')이나 없으면 null */
export const clockMinutes = (time: string | null | undefined) => {
  const match = time?.trim().match(/^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$/);
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
};

/** 한국 시각으로 지금이 하루 중 몇 분째인지 */
export const kstMinutes = (now = Date.now()) => {
  const d = new Date(now + 9 * 3600_000);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
};

/**
 * 시각이 지났는데 아직 안 끝난 일인가. 숫자 시각이 있는 오늘 접수 건만 본다.
 * 시각이 없는 투약('점심 식후')은 언제까지인지 알 수 없어서 지났다고 하지 않는다.
 */
export const isLate = (c: Pick<CareItem, "status" | "created_at" | "updated_at">, time: string | null, now = Date.now()) => {
  const minutes = clockMinutes(time);
  const open = c.status === "received" || c.status === "assigned";
  const received = (c.created_at ?? c.updated_at).slice(0, 10);
  const today = new Date(now + 9 * 3600_000).toISOString().slice(0, 10);
  return open && minutes !== null && received === today && minutes < kstMinutes(now);
};
